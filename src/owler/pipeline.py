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


def _dnorm(s: str) -> str:
    return " ".join(s.replace("*", "").replace("`", "").replace("_", " ").lower().split())


_DEF_CONN = r"(?:\s*\([^)]*\))?\s*(?:is|are|was|refers to|means|represents|describes|defines|denotes|:|\u2014|\u2013|-|=)\s"
_DEF_VERB_START = re.compile(r"^\s*(?:is|are|was|were|must|can|cannot|should|will|may|it|its|it's|has|have|does|do)\b",
                             re.IGNORECASE)


class DefinitionShapeFilter:
    """A free-text definition must look like one (decision 71). For S1 facts of a predicate with `shape: definition`:
    the text has at least 3 words and does not start with a verb ("is required in prod", "must be set"), and the
    passage defines the subject: it says "X is / means / refers to / X: ..." on the quote's line, or the quote comes
    right under a heading that names X. Usage notes, values, list items and the neighbouring term's text fail."""

    name = "definition_shape"

    def __init__(self, predicates: set[str]):
        self.predicates = predicates

    def check(self, cand: Candidate, chunk_text: str) -> str | None:
        if cand.origin != "s1" or cand.predicate not in self.predicates or isinstance(cand.object, Ref):
            return None
        text = str(cand.object)
        if len(text.split()) < 3 or _DEF_VERB_START.match(text):
            return "not_a_definition"
        names = {n for n in (_dnorm(cand.subject.label or ""), _dnorm(cand.subject.key or "")) if n}
        span = locate_quote(chunk_text, cand.quote or "")
        if not names or not span:
            return "not_a_definition"
        start = span[0]
        before = [ln for ln in chunk_text[:start].splitlines() if ln.strip()]
        line_start = chunk_text.rfind("\n", 0, start) + 1
        if before and chunk_text[line_start:start].strip() == "" and before[-1].lstrip().startswith("#") \
                and any(n in _dnorm(before[-1]) for n in names):
            return None                                          # right under a heading naming the subject
        line = _dnorm(chunk_text[line_start:span[1]])
        if any(re.search(re.escape(n) + _DEF_CONN, line) for n in names):
            return None                                          # "X is ...", "X: ...", "X (abbr) means ..."
        return "not_a_definition"
