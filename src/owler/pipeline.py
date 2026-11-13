"""Typed pipe-and-filter for candidates, run before any database work.

Each filter has one job and returns a reason string to reject, or None to pass. The first rejection wins and
becomes the quarantine reason, so the proposals queue says exactly which rule stopped a candidate.
The expensive, stateful steps (entity resolution, SHACL delta gate, categorizer support check) stay in the engine.
"""

from __future__ import annotations

import re
from typing import Protocol

from .evidence import locate_quote
from .models import Candidate, Ref


class Filter(Protocol):
    name: str

    def check(self, cand: Candidate, chunk_text: str) -> str | None: ...


class ModalityFilter:
    """The extractor labels each fact factual / hypothetical / counterfactual / negated.
    Only factual statements may become assertions; the rest are kept for review, with their quote."""

    name = "modality"

    def check(self, cand: Candidate, chunk_text: str) -> str | None:
        return None if cand.modality == "factual" else f"non_factual:{cand.modality}"


class SelfLoopFilter:
    name = "self_loop"

    def check(self, cand: Candidate, chunk_text: str) -> str | None:
        if isinstance(cand.object, Ref):
            a = (cand.subject.key or cand.subject.label or "").strip().lower()
            b = (cand.object.key or cand.object.label or "").strip().lower()
            if a and a == b and cand.subject.cls == cand.object.cls:
                return "self_reference"
        return None


_SEP = re.compile(r"\s*(?:[,;|/+&\u2022\u00b7]|\s(?:and|or|y|e|o)\s)\s*", re.IGNORECASE)


def _item(s: str) -> str:
    s = re.sub(r"\([^)]*\)", " ", s)                         # "(note)"
    s = re.sub(r"^[\s>*\-+#\d.)\[\]]*", "", s)                  # bullets, numbering, headings
    return " ".join(s.replace("`", "").replace("*", "").replace("_", " ").replace('"', "").lower().split())


def listed_items(quote: str) -> list[set[str]]:
    """Per line of the quote, the items of the list it holds (the part after the last colon), normalised."""
    out = []
    for line in quote.splitlines():
        tail = line.rsplit(":", 1)[-1] if ":" in line else line
        items = {i for i in (_item(x) for x in _SEP.split(tail)) if i}
        if len(items) > 1:
            out.append(items)
    return out


class CoListedFilter:
    """A relation between two names the quote only lists side by side is not stated (decision 58): "tools: a, b, c"
    says nothing about how a and c relate. Refuses an S1 entity-to-entity fact when, on one line of its quote, both
    names are whole items of the same list (separated by commas, slashes, pipes, `and`, `or` ...)."""

    name = "co_listed"

    def check(self, cand: Candidate, chunk_text: str) -> str | None:
        if cand.origin != "s1" or not isinstance(cand.object, Ref) or not cand.quote:
            return None
        a = _item(cand.subject.label or cand.subject.key or "")
        b = _item(cand.object.label or cand.object.key or "")
        if a and b and any(a in items and b in items for items in listed_items(cand.quote)):
            return "co_listed"
        return None


class QuoteGroundingFilter:
    """The quote must appear in the chunk (whitespace tolerant and case sensitive, see evidence.locate_quote)."""

    name = "quote_grounding"

    def __init__(self, min_len: int = 0, locate=locate_quote):
        self.locate, self.min_len = locate, min_len

    def check(self, cand: Candidate, chunk_text: str) -> str | None:
        quote = cand.quote or chunk_text[:300]
        if cand.origin == "s1" and len(quote.strip()) < self.min_len:     # "a" or "the" would ground anywhere
            return "quote_too_short"
        return None if self.locate(chunk_text, quote) else "quote_not_in_source"


class Pipeline:
    def __init__(self, filters: list[Filter]):
        self.filters = filters

    def reject_reason(self, cand: Candidate, chunk_text: str) -> str | None:
        for f in self.filters:
            reason = f.check(cand, chunk_text)
            if reason:
                return reason
        return None
