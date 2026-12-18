"""Drift against the sources' current state (decision 88).

`verify` proves each quote still matches the copy the store keeps. Drift asks the other question: does the source
itself still say it? For every source URI with a recorded origin (the file path, the database connection and
query, or the repository an ingest read), the current content is read again (read-only), chunked exactly as
ingestion does, and compared with what the store holds:

- `unchanged`: same bytes as the newest stored version (for a rendered file, decision 111: the same original
  bytes, or a new original whose rendition is the same text);
- `changed`: facts whose every quote from this URI is no longer in the current content (`facts_gone`) and current
  chunks that no stored version of the URI has (`new_items`: unread sections, rows or commits);
- `gone`: the origin cannot be read any more (file deleted, connection down);
- `no_origin`: ingested before origins were recorded, or from bytes (`--root DIR` maps `file:NAME` to DIR/NAME).

Nothing is written; re-ingesting the source is how a store catches up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .evidence import locate_quote
from .query import LIVE
from .sources import chunk_blob
from .store import Store

MAX_LIST = 20


def _origins(st: Store) -> dict[str, dict]:
    """uri -> the origin recorded by the newest ingest run of it."""
    out: dict[str, dict] = {}
    for r in st.conn.execute("SELECT params FROM run WHERE kind='ingest' ORDER BY started_at, id").fetchall():
        p = json.loads(r["params"] or "{}")
        if p.get("uri") and p.get("origin"):
            out[p["uri"]] = p["origin"]
    return out


def _read(st: Store, uri: str, kind: str, origin: dict | None, root: Path | None) -> tuple[bytes | None, str]:
    """Current bytes of the source, or (None, why)."""
    if origin is None and root is not None and uri.startswith("file:"):
        origin = {"type": "file", "path": str(root / uri[5:])}
    if origin is None:
        return None, "no_origin"
    try:
        if origin["type"] == "file":
            p = Path(origin["path"])
            return (p.read_bytes(), "") if p.is_file() else (None, f"file not found: {p}")
        if origin["type"] == "db":
            from . import connections
            spec = st.schema.sources.get(kind)
            if not spec or not spec.query:
                return None, f"source kind {kind} has no query in schema.yaml"
            ref = origin["connection"]
            try:
                conn = connections.resolve(ref)
            except Exception:
                if not origin.get("path"):
                    raise
                conn = connections.resolve(origin["path"])
            return connections.snapshot(connections.fetch(conn, spec.query)), ""
        if origin["type"] == "git_file":          # code at a pinned commit: compared with the branch's HEAD now
            import subprocess
            r = subprocess.run(["git", "-C", origin["repo"], "show", f"HEAD:{origin['path']}"], capture_output=True, check=False)
            return (r.stdout, "") if r.returncode == 0 else (None, f"not at HEAD: {origin['path']}")
        if origin["type"] == "blob":              # an object in a bucket (decision 112)
            from . import blobs, connections
            conn = connections.resolve(origin["connection"])
            got = blobs.read(conn, [origin["url"]])
            return (got[0].data, "") if got else (None, f"no object {origin['url']}")
        if origin["type"] == "git":
            from .engine import git_log_bytes
            return git_log_bytes(Path(origin["repo"]))[0], ""
    except Exception as e:  # noqa: BLE001 - an unreadable origin is a finding, not a crash
        return None, f"{type(e).__name__}: {str(e)[:160]}"
    return None, f"unknown origin type {origin.get('type')!r}"


def check(st: Store, root: Path | None = None, limit: int = MAX_LIST) -> dict:
    ns = st.cfg.namespace
    origins = _origins(st)
    srcs = st.conn.execute("SELECT id, uri, kind, sha256, ingested_at FROM source WHERE namespace=? "
                           "ORDER BY uri, ingested_at, id", (ns,)).fetchall()
    by_uri: dict[str, list] = {}
    for s in srcs:
        by_uri.setdefault(s["uri"], []).append(s)
    results, totals = [], {"unchanged": 0, "changed": 0, "gone": 0, "no_origin": 0}
    for uri, versions in by_uri.items():
        newest = versions[-1]
        kind = newest["kind"]
        spec = st.schema.sources.get(kind)
        data, why = _read(st, uri, kind, origins.get(uri), root)
        entry = {"uri": uri, "kind": kind, "origin": origins.get(uri)}
        if data is None:
            status = "no_origin" if why == "no_origin" else "gone"
            totals[status] += 1
            results.append({**entry, "status": status, **({"detail": why} if why != "no_origin" else {})})
            continue
        org = origins.get(uri) or {}
        if org.get("converter") and spec:               # a rendered file (decision 111): compare the original first
            if hashlib.sha256(data).hexdigest() == org.get("original_sha256"):
                totals["unchanged"] += 1
                results.append({**entry, "status": "unchanged"})
                continue
            try:
                from .engine import render_file
                data = render_file(st.cfg, spec, data, Path(org.get("path") or org.get("url", "")).suffix).data
            except Exception as e:  # noqa: BLE001 - a file the converter cannot read any more is a finding
                totals["gone"] += 1
                results.append({**entry, "status": "gone", "detail": f"cannot render: {type(e).__name__}: {e}"[:200]})
                continue
        if hashlib.sha256(data).hexdigest() == newest["sha256"]:
            totals["unchanged"] += 1
            results.append({**entry, "status": "unchanged"})
            continue
        fmt = spec.format if spec else "text"
        current = [t for t, _ in chunk_blob(fmt, data.decode("utf-8", errors="replace"))]
        ids = [v["id"] for v in versions]
        ph = ",".join("?" * len(ids))
        stored = {r["text"] for r in st.conn.execute(f"SELECT text FROM chunk WHERE source_id IN ({ph})", ids)}
        new_items = [t for t in current if t not in stored]
        quotes: dict[str, list] = {}
        for r in st.conn.execute(
                f"SELECT a.id, a.predicate, a.object, a.object_is_entity, s.label sl, s.canonical_key sk, "
                f"o.label ol, o.canonical_key ok, v.quote FROM evidence v JOIN assertion a ON a.id=v.assertion_id "
                f"JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
                f"WHERE v.source_id IN ({ph}) AND {LIVE.replace('$t', 'NULL')}", ids).fetchall():
            quotes.setdefault(r["id"], []).append(r)
        gone = []
        for aid, rows in quotes.items():
            if any(any(locate_quote(t, r["quote"]) for t in current) for r in rows):
                continue
            r = rows[0]
            obj = (r["ok"] or r["ol"]) if r["object_is_entity"] else r["object"]
            gone.append({"assertion_id": aid, "subject": r["sk"] or r["sl"], "predicate": r["predicate"],
                         "object": obj, "quote": r["quote"]})
        totals["changed"] += 1
        results.append({**entry, "status": "changed", "facts_gone": len(gone), "new_items": len(new_items),
                        "facts_gone_list": gone[:limit],
                        "new_items_list": [" ".join(t.split())[:160] for t in new_items[:limit]]})
    drifted = sum(r.get("facts_gone", 0) > 0 or r.get("new_items", 0) > 0 or r["status"] == "gone"
                  for r in results)
    return {"sources": len(results), "drifted": drifted, **totals, "results": results}
