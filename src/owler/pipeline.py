"""Typed pipe-and-filter for candidates, run before any database work.

Each filter has one job and returns a reason string to reject, or None to pass. The first rejection wins and
becomes the quarantine reason, so the proposals queue says exactly which rule stopped a candidate.
The expensive, stateful steps (entity resolution, SHACL delta gate, categorizer support check) stay in the engine.
"""

from __future__ import annotations

from typing import Protocol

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


class QuoteGroundingFilter:
    """The quote must appear in the chunk (whitespace tolerant and case sensitive, see engine.locate_quote)."""

    name = "quote_grounding"

    def __init__(self, locate, min_len: int = 0):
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
