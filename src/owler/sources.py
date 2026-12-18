"""Content-addressed source storage, chunking and re-verification."""

from __future__ import annotations

import hashlib
import json
import re
from itertools import pairwise
from pathlib import Path

from .config import Config
from .models import Record


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cas_path(cfg: Config, sha: str) -> Path:
    return cfg.sources_dir / sha[:2] / sha[2:4] / f"{sha}.bin"


def cas_put(cfg: Config, data: bytes) -> str:
    sha = sha256(data)
    p = cas_path(cfg, sha)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    return sha


def cas_get(cfg: Config, sha: str) -> bytes:
    return cas_path(cfg, sha).read_bytes()


# ---- chunkers: return [(chunk_text, locator)] -------------------------------------------------

def _json_items(text: str) -> list:
    text = text.strip()
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


_FENCED = re.compile(r"^(```|~~~)[^\n]*\n.*?^\1[ \t]*\r?$", re.MULTILINE | re.DOTALL)


def fenced_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every fenced code block; chunk boundaries never fall inside one (decision 49)."""
    return [(m.start(), m.end()) for m in _FENCED.finditer(text)]


def _inside(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a < pos < b for a, b in spans)


_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def section_path(text: str, start: int) -> list[str]:
    """The markdown headings text[start:] sits under, outermost first (decision 102). A heading at `start` itself is
    the chunk's own and is not part of the path; headings inside fenced code are not headings."""
    fences = fenced_spans(text)
    stack: list[tuple[int, str]] = []
    for m in _HEADING.finditer(text, 0, start):
        if _inside(m.start(), fences):
            continue
        lvl = len(m.group(1))
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        stack.append((lvl, re.sub(r"[*_`]+", "", m.group(2)).strip()))
    own = _HEADING.match(text, start)
    if own and not _inside(start, fences):        # the chunk's own heading closes the deeper sections above it
        stack = [x for x in stack if x[0] < len(own.group(1))]
    return [t for _, t in stack]


def _group_paragraphs(text: str, start: int, end: int, limit: int,
                      fences: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """Split text[start:end] on blank lines into spans no longer than `limit` (best effort), never inside a fence."""
    spans, cur_s = [], start
    for m in re.finditer(r"\n\s*\n", text[start:end]):
        cut = start + m.end()
        if fences and _inside(cut, fences):
            continue
        if cut - cur_s >= limit:
            spans.append((cur_s, cut))
            cur_s = cut
    if cur_s < end:
        spans.append((cur_s, end))
    return spans


def _yaml_items(text: str) -> list[dict]:
    """Entries of a YAML file: a top-level list, or the one list a top-level mapping holds (e.g. `entries:`).
    Dates stay as written (ISO text), so a quote matches the file's own value."""
    import yaml

    class _Loader(yaml.SafeLoader):
        pass
    _Loader.yaml_implicit_resolvers = {k: [(t, r) for t, r in v if t != "tag:yaml.org,2002:timestamp"]
                                       for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
    data = yaml.load(text, Loader=_Loader)
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        data = lists[0] if len(lists) == 1 else []
    return [d for d in (data or []) if isinstance(d, dict)]


def _csv_rows(text: str) -> list[dict]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text)))


def chunk_blob(fmt: str, text: str) -> list[tuple[str, dict]]:
    """Chunks of a source text. For a rendered file (decision 111) `text` is its rendition, not the original bytes."""
    from . import media
    out: list[tuple[str, dict]] = []
    if fmt in media.PAGED:
        return media.paged_chunks(text, _group_paragraphs)
    if fmt in media.TIMED:
        return media.timed_chunks(text)
    if fmt == "xlsx":
        for i, item in enumerate(_json_items(text)):
            out.append((Record.canon_json(item), {"type": "json_index", "index": i, "sheet": item.get("_sheet"),
                                                  "row": item.get("_row")}))
        return out
    if fmt in media.MARKDOWN_LIKE:
        out = chunk_blob("markdown", text)
        if fmt == "pptx":
            for _, loc in out:
                n = media.slide_of(text, loc["start"])
                if n is not None:
                    loc["slide"] = n
        return out
    if fmt in ("json", "sql"):          # sql: the JSONL snapshot `ingest-db` wrote (decision 81)
        for i, item in enumerate(_json_items(text)):
            out.append((Record.canon_json(item), {"type": "json_index", "index": i}))
    elif fmt == "yaml":                 # authored entries (decision 91): a list, or a mapping holding one list
        for i, item in enumerate(_yaml_items(text)):
            out.append((Record.canon_json(item), {"type": "json_index", "index": i, "yaml": True}))
    elif fmt == "csv":
        for i, row in enumerate(_csv_rows(text)):
            out.append((Record.canon_json(row), {"type": "json_index", "index": i, "csv": True}))
    elif fmt == "markdown":
        fences = fenced_spans(text)
        heads = [m.start() for m in re.finditer(r"^#{1,6} ", text, flags=re.MULTILINE) if not _inside(m.start(), fences)]
        bounds = sorted(set([0] + heads + [len(text)]))
        for s, e in pairwise(bounds):
            if not text[s:e].strip():
                continue
            first = text[s:e].splitlines()[0].lstrip("# ").strip()
            slug = re.sub(r"[^a-z0-9]+", "-", first.lower()).strip("-")
            for a, b in _group_paragraphs(text, s, e, 1500, fences):
                if text[a:b].strip():
                    out.append((text[a:b], {"type": "span", "start": a, "end": b, "slug": slug}))
    elif fmt == "text":
        for a, b in _group_paragraphs(text, 0, len(text), 1200):
            if text[a:b].strip():
                out.append((text[a:b], {"type": "span", "start": a, "end": b}))
    elif fmt == "code":                 # a file at a commit (decision 89): blocks between blank lines, with lines
        for a, b in _group_paragraphs(text, 0, len(text), 1500):
            if text[a:b].strip():
                out.append((text[a:b], {"type": "span", "start": a, "end": b, "line": text.count("\n", 0, a) + 1}))
    elif fmt == "gitlog":
        pos = 0
        for part in text.split("\x1e"):
            end = pos + len(part)
            if part.strip():
                out.append((part, {"type": "span", "start": pos, "end": end}))
            pos = end + 1
    else:
        raise ValueError(f"unknown format {fmt!r}")
    return out


def chunk_text_from_locator(fmt_text: str, locator: dict) -> str:
    """Recompute a chunk's text from the raw source text and its locator (used by verify)."""
    if locator["type"] == "span":
        return fmt_text[locator["start"] : locator["end"]]
    if locator["type"] == "json_index":
        rows = (_csv_rows(fmt_text) if locator.get("csv") else _yaml_items(fmt_text) if locator.get("yaml")
                else _json_items(fmt_text))
        return Record.canon_json(rows[locator["index"]])
    raise ValueError(locator)


def store_source(cfg: Config, conn, ns: str, path: Path | None, data: bytes,
                 kind: str, fmt: str, uri: str, new_id) -> tuple[str, bool]:
    """Store blob and chunks. Returns (source_id, created). Idempotent on (ns, sha, kind)."""
    sha = cas_put(cfg, data)
    row = conn.execute("SELECT id FROM source WHERE namespace=? AND sha256=? AND kind=?", (ns, sha, kind)).fetchone()
    if row:
        return row["id"], False
    text = data.decode("utf-8")
    chunks = chunk_blob(fmt, text)
    sid = new_id("S")
    conn.execute("BEGIN TRANSACTION")
    try:
        conn.execute("INSERT INTO source(id, namespace, sha256, kind, uri, size) VALUES(?,?,?,?,?,?)",
                     (sid, ns, sha, kind, uri, len(data)))
        for i, (t, loc) in enumerate(chunks):
            conn.execute("INSERT INTO chunk(id, source_id, ord, text, locator) VALUES(?,?,?,?,?)",
                         (new_id("C"), sid, i, t, json.dumps(loc)))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return sid, True
