"""Plain data objects exchanged between S0/S1 and the gate."""

from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class Ref:
    cls: str
    key: str | None = None      # exact identifier (S0): "#12", "ADR-7", a SHA
    label: str | None = None    # surface form; used for unkeyed entities

    @property
    def display(self) -> str:
        return self.key or self.label or "?"


@dataclass
class Candidate:
    subject: Ref
    predicate: str
    object: Ref | str         # str = literal value
    quote: str | None = None    # verbatim text from the chunk that supports the fact
    valid_from: str | None = None
    origin: str = "s0"          # s0 | s1
    kind: str = "fact"          # fact | observation | inference
    s1_rank: float | None = None
    chunk_id: str | None = None
    source_id: str | None = None
    note: str | None = None
    modality: str = "factual"   # factual | hypothetical | counterfactual | negated (set by the extractor)
    gap: dict | None = None     # discovery mode: {relation, subject_kind, object_kind} when nothing in the schema fits
    alias: dict | None = None   # glossary (decision 90): {raw, lang, code} stored as a name of the subject when accepted


@dataclass
class Record:
    """What a mapper receives: one chunk of a source."""
    kind: str
    text: str
    ord: int
    source_uri: str
    data: dict | None = None    # parsed JSON row for json sources

    def default_quote(self, n: int = 300) -> str:
        return self.text[:n]

    @staticmethod
    def canon_json(obj) -> str:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False)


@dataclass
class Outcome:
    status: str                 # accepted | duplicate | quarantined | skipped
    reason: str | None = None
    assertion_id: str | None = None
    detail: dict = field(default_factory=dict)
