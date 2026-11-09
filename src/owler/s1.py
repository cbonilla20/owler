"""System 1 extraction: local LLM, JSON-schema constrained to the domain's classes and predicates."""

from __future__ import annotations

from .llm import LLM, BadModelOutput
from .models import Candidate, Ref
from .schema import Schema

SYSTEM = (
    "You extract facts from a document chunk into JSON. Use ONLY the allowed classes and predicates. "
    "'quote' must be copied verbatim from the text (the phrase or sentence stating the fact). "
    "Write names exactly as in the text (for example ADR-3 or #12). Do not invent facts. "
    "Set 'modality' to 'factual' only when the text asserts the fact as true. Use 'negated' for 'does not ...', "
    "'hypothetical' for 'would', 'could' or 'might' statements and plans, and 'counterfactual' for something "
    "that was considered or rejected and will not happen. "
    "If nothing applies, return an empty list."
)


def _scope(schema: Schema, preds: list[str] | None) -> tuple[list[str], list[str]]:
    """Classes and predicates the extractor sees. None = every class and every s1 predicate (the original prompt).
    A list = those predicates and only the classes their domain and range use (with subclasses)."""
    if preds is None:
        return list(schema.classes), [p for p, d in schema.predicates.items() if d.s1]
    used = {c for p in preds for c in schema.predicates[p].domains() + schema.predicates[p].ranges()}
    classes = [c for c in schema.classes if any(a in used for a in schema.ancestors(c))]
    return classes, [p for p in schema.predicates if p in preds]


def schema_card(schema: Schema, preds: list[str] | None = None) -> str:
    classes, plist = _scope(schema, preds)
    lines = ["Classes:"]
    for c in classes:
        d = schema.classes[c]
        kp = f" (id pattern {d.key_pattern})" if d.key_pattern else ""
        lines.append(f"- {c}{kp}: {d.description}")
    lines.append("Predicates:")
    for p in plist:
        d = schema.predicates[p]
        if d.s1:
            lines.append(f"- {p}: {'|'.join(d.domains())} -> {'|'.join(d.ranges())}: {d.description}")
    return "\n".join(lines)


def output_schema(schema: Schema, preds_in: list[str] | None = None) -> dict:
    cls, preds = _scope(schema, preds_in)
    classes = cls + ["literal"]
    item = {
        "type": "object",
        "properties": {
            "subject_class": {"type": "string", "enum": list(schema.classes)},
            "subject": {"type": "string"},
            "predicate": {"type": "string", "enum": preds},
            "object_class": {"type": "string", "enum": classes},
            "object": {"type": "string"},
            "modality": {"type": "string", "enum": ["factual", "hypothetical", "counterfactual", "negated"]},
            "quote": {"type": "string"},
        },
        "required": ["subject_class", "subject", "predicate", "object_class", "object", "modality", "quote"],
        "additionalProperties": False,
    }
    return {"type": "object", "properties": {"facts": {"type": "array", "items": item}},
            "required": ["facts"], "additionalProperties": False}


def windows(text: str, size: int) -> list[str]:
    """Split text longer than `size` into overlapping windows, cutting at a line or sentence end when one is near.
    The overlap (a fifth of the window, at most 500 chars) keeps a fact that straddles a cut inside one window."""
    if len(text) <= size:
        return [text]
    overlap = min(500, size // 5)
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = max(text.rfind("\n", start + size // 2, end), text.rfind(". ", start + size // 2, end))
            end = cut + 1 if cut > 0 else end
        out.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


class S1Extractor:
    def __init__(self, llm: LLM, schema: Schema, max_chars: int = 3500, overflow: str = "window"):
        self.llm, self.schema = llm, schema
        self.max_chars, self.overflow = max_chars, overflow
        self.bad_outputs = 0
        self.windows_extra = 0          # extra model calls caused by windowing long chunks
        self.truncated_chunks = 0       # chunks cut by overflow="truncate"
        self.truncated_chars = 0        # characters the model never saw
        self._scopes: dict = {}

    def _prompt(self, preds: list[str] | None) -> tuple[str, dict]:
        key = None if preds is None else tuple(preds)
        if key not in self._scopes:
            self._scopes[key] = (schema_card(self.schema, preds), output_schema(self.schema, preds))
        return self._scopes[key]

    def extract(self, text: str, doc_entity: Ref | None, preds: list[str] | None = None) -> list[Candidate]:
        """`preds`: the predicates this source may yield (None = every s1 predicate, the original prompt)."""
        card, out_schema = self._prompt(preds)
        if not out_schema["properties"]["facts"]["items"]["properties"]["predicate"]["enum"] or not text.strip():
            return []
        if len(text) <= self.max_chars:
            parts = [text]              # the common case: prompt identical to earlier versions, caches stay valid
        elif self.overflow == "truncate":
            parts = [text[:self.max_chars]]
            self.truncated_chunks += 1
            self.truncated_chars += len(text) - self.max_chars
        else:
            parts = windows(text, self.max_chars)
            self.windows_extra += len(parts) - 1
        cands, seen = [], set()
        for part in parts:
            for c in self._extract_one(part, doc_entity, card, out_schema):
                k = (c.subject.cls, c.subject.key or c.subject.label, c.predicate, str(c.object), c.quote)
                if k not in seen:       # overlapping windows can return the same fact twice
                    seen.add(k)
                    cands.append(c)
        return cands

    def _extract_one(self, text: str, doc_entity: Ref | None, card: str, out_schema: dict) -> list[Candidate]:
        doc = f"This document is about {doc_entity.cls} {doc_entity.display}.\n" if doc_entity else ""
        user = f"{card}\n\n{doc}Text:\n{text}"
        try:
            res = self.llm.chat_json(SYSTEM, user, out_schema, name="facts")
        except BadModelOutput:
            self.bad_outputs += 1       # counted by the engine; the chunk is skipped, the run continues
            return []
        cands = []
        for f in res.get("facts", []):
            if not (f["subject"].strip() and f["object"].strip() and f["quote"].strip()):
                continue
            sref = Ref(f["subject_class"], key=self.schema.extract_key(f["subject_class"], f["subject"]),
                       label=f["subject"].strip())
            if f["object_class"] == "literal":
                obj: Ref | str = f["object"].strip()
            else:
                obj = Ref(f["object_class"], key=self.schema.extract_key(f["object_class"], f["object"]),
                          label=f["object"].strip())
            cands.append(Candidate(sref, f["predicate"], obj, quote=f["quote"].strip(), origin="s1",
                              modality=f.get("modality", "unknown")))
        return cands
