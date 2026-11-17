"""Quotes and their verification: where a quote sits in a chunk, and whether stored evidence still matches its source.

No dependency on the engine or the store: the write path (quote grounding), `verify`, `evidence`/`lineage` and the
dashboard all use the same two rules.
"""

from __future__ import annotations

import json
import re

from .config import Config
from .sources import cas_get, chunk_text_from_locator, sha256


def locate_quote(chunk_text: str, quote: str) -> tuple[int, int] | None:
    """Offsets of `quote` in the chunk; whitespace-insensitive, case-sensitive."""
    i = chunk_text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    toks = quote.split()
    if not toks:
        return None
    m = re.search(r"\s+".join(re.escape(t) for t in toks), chunk_text)
    if m:
        return m.start(), m.end()
    # Markdown emphasis is not text: a model quoting *"x"* as "x", or `name` as name, still quotes the source.
    # The span returned is the source's own text, markup included, so the stored quote stays verbatim.
    mk = "[*_`]*"
    toks = [t for t in (re.sub(r"[*_`]", "", t) for t in toks) if t]
    if not toks:
        return None
    pat = r"\s+".join(mk + "".join(re.escape(ch) + mk for ch in t) for t in toks)
    m = re.search(pat, chunk_text)
    if not m:
        return None
    a, b = m.start(), m.end()
    while a < b and chunk_text[a] in "*_`" and quote.lstrip()[:1] not in "*_`":
        a += 1                          # do not start or end the evidence on stray markup
    while b > a and chunk_text[b - 1] in "*_`" and quote.rstrip()[-1:] not in "*_`":
        b -= 1
    return a, b


def code_location(uri: str, anchor: dict) -> str | None:
    """`path:first-last @ sha12` for evidence from a file read at a commit (decision 89), else None."""
    if not uri.startswith("git:") or "lines" not in anchor:
        return None
    at = uri[4:].split("@", 1)
    if len(at) != 2 or ":" not in at[1]:
        return None
    sha, path = at[1].split(":", 1)
    a, b = anchor["lines"]
    return f"{path}:{a}" + (f"-{b}" if b != a else "") + f" @ {sha}"


def read_verified(cfg: Config, sha: str) -> str | None:
    """The text of a content-addressed source blob, or None when it is missing or no longer hashes to `sha`."""
    try:
        raw = cas_get(cfg, sha)
        return raw.decode() if sha256(raw) == sha else None
    except Exception:  # noqa: BLE001 - any read or decode problem means "not verified"
        return None


def quote_holds(text: str, locator: str, chunk_text: str, anchor_type: str, anchor: str, quote: str) -> bool:
    """The stored chunk is still where its locator says in the source text, and the quote is still at its anchor."""
    try:
        chunk = chunk_text_from_locator(text, json.loads(locator))
        if chunk != chunk_text:
            return False
        a = json.loads(anchor)
        src = text if anchor_type == "span" else chunk
        return src[a["start"]: a["end"]] == quote
    except Exception:  # noqa: BLE001 - a malformed locator or anchor is a failed verification
        return False


class Verifier:
    """Re-verifies evidence rows, reading each source blob once."""

    def __init__(self, cfg: Config):
        self.cfg, self.blobs = cfg, {}

    def text(self, sha: str) -> str | None:
        if sha not in self.blobs:
            self.blobs[sha] = read_verified(self.cfg, sha)
        return self.blobs[sha]

    def check(self, sha: str, locator: str, chunk_text: str, anchor_type: str, anchor: str, quote: str) -> bool:
        text = self.text(sha)
        return text is not None and quote_holds(text, locator, chunk_text, anchor_type, anchor, quote)
