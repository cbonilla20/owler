"""System 1 extraction: local LLM, JSON-schema constrained to the domain's classes and predicates."""

from __future__ import annotations

from .llm import LLM, BadModelOutput
from .models import Candidate, Ref
from .schema import ANY, Schema, alias_texts

SYSTEM = (
    "You extract facts from a document chunk into JSON. Use ONLY the allowed classes and predicates. "
    "'quote' must be copied verbatim from the text (the phrase or sentence stating the fact). "
    "Write names exactly as in the text (for example ADR-3 or #12). Do not invent facts. "
    "Set 'modality' to 'factual' only when the text asserts the fact as true. Use 'negated' for 'does not ...', "
    "'hypothetical' for 'would', 'could' or 'might' statements and for options or wishes not yet decided, and "
    "'counterfactual' for something that was considered or rejected and will not happen. A decision or design the "
    "text adopts is 'factual' even in the future tense ('We will use X', 'X will call Y', a spec of what is built). "
    "If nothing applies, return an empty list."
)

# Discovery mode (decision 47): an exit for facts the schema cannot hold, so new categories come from evidence.
DISCOVER = (
    " Discovery mode: if the text states a clear relation that no allowed predicate expresses, use predicate "
    "'other' and write the relation as a short verb phrase in 'relation' (for example 'is part of', 'implements'). "
    "If no allowed class fits an entity, use class 'Other' and write what kind of thing it is in 'subject_kind' or "
    "'object_kind' (for example 'principle', 'release'). Prefer an allowed predicate or class whenever one fits. "
    "Leave 'relation', 'subject_kind' and 'object_kind' empty otherwise."
)
OTHER_P, OTHER_C = "other", "Other"


def _scope(schema: Schema, preds: list[str] | None) -> tuple[list[str], list[str]]:
    """Classes and predicates the extractor sees. None = every class and every s1 predicate (the original prompt).
    A list = those predicates and only the classes their domain and range use (with subclasses)."""
    if preds is None:
        return list(schema.classes), [p for p, d in schema.predicates.items() if d.s1]
    used = {c for p in preds for c in schema.predicates[p].domains() + schema.predicates[p].ranges()}
    classes = [c for c in schema.classes if any(a in used for a in schema.ancestors(c))]
    return classes, [p for p in schema.predicates if p in preds]


def _aka(aliases: list) -> str:
    """Other names in the card, only when the schema gives some (decision 105): a schema without aliases keeps its
    prompt, and so its recorded answers, byte for byte."""
    names = alias_texts(aliases)
    return f" (also called {', '.join(names)})" if names else ""


def schema_card(schema: Schema, preds: list[str] | None = None) -> str:
    classes, plist = _scope(schema, preds)
    lines = ["Classes:"]
    for c in classes:
        d = schema.classes[c]
        kp = f" (id pattern {d.key_pattern})" if d.key_pattern else ""
        lines.append(f"- {c}{kp}{_aka(d.aliases)}: {d.description}")
    if any(ANY in schema.predicates[p].domains() + schema.predicates[p].ranges() for p in plist if schema.predicates[p].s1):
        lines.append(f"- {ANY}: any of the classes above")
    lines.append("Predicates:")
    for p in plist:
        d = schema.predicates[p]
        if d.s1:
            lines.append(f"- {p}{_aka(d.aliases)}: {'|'.join(d.domains())} -> {'|'.join(d.ranges())}: {d.description}")
    return "\n".join(lines)


def output_schema(schema: Schema, preds_in: list[str] | None = None, discover: bool = False) -> dict:
    cls, preds = _scope(schema, preds_in)
    classes = cls + ["literal"] + ([OTHER_C] if discover else [])
    if discover:
        preds = preds + [OTHER_P]
    item = {
        "type": "object",
        "properties": {
            # only the classes in scope (decision 80): a class S1 never uses, e.g. one filled from tables, does
            # not move the cache keys of every prompt
            "subject_class": {"type": "string", "enum": cls + ([OTHER_C] if discover else [])},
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
    if discover:
        for k in ("relation", "subject_kind", "object_kind"):
            item["properties"][k] = {"type": "string"}
            item["required"].append(k)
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

    def _prompt(self, preds: list[str] | None, discover: bool = False) -> tuple[str, dict]:
        key = (None if preds is None else tuple(preds), discover)
        if key not in self._scopes:
            self._scopes[key] = (schema_card(self.schema, preds), output_schema(self.schema, preds, discover))
        return self._scopes[key]

    def extract(self, text: str, doc_entity: Ref | None, preds: list[str] | None = None,
                discover: bool = False, context: str = "") -> list[Candidate]:
        """`preds`: the predicates this source may yield (None = every s1 predicate, the original prompt).
        `discover`: allow 'other' / 'Other' answers for facts the schema cannot hold (they always go to review)."""
        card, out_schema = self._prompt(preds, discover)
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
            for c in self._extract_one(part, doc_entity, card, out_schema, discover, context):
                k = (c.subject.cls, c.subject.key or c.subject.label, c.predicate, str(c.object), c.quote)
                if k not in seen:       # overlapping windows can return the same fact twice
                    seen.add(k)
                    cands.append(c)
        return cands

    def _extract_one(self, text: str, doc_entity: Ref | None, card: str, out_schema: dict,
                     discover: bool = False, context: str = "") -> list[Candidate]:
        doc = f"This document is about {doc_entity.cls} {doc_entity.display}.\n" if doc_entity else ""
        if context:                     # decision 102; without it the prompt is unchanged, so caches stay valid
            doc += f"Section: {context} (where the text sits in its document; quote only from the text).\n"
        user = f"{card}\n\n{doc}Text:\n{text}"
        try:
            res = self.llm.chat_json(SYSTEM + (DISCOVER if discover else ""), user, out_schema, name="facts")
        except BadModelOutput:
            self.bad_outputs += 1       # counted by the engine; the chunk is skipped, the run continues
            return []
        cands = []
        for f in res.get("facts", []):
            if not (f["subject"].strip() and f["object"].strip() and f["quote"].strip()):
                continue
            key = lambda cls, s: self.schema.extract_key(cls, s) if cls in self.schema.classes else None
            sref = Ref(f["subject_class"], key=key(f["subject_class"], f["subject"]), label=f["subject"].strip())
            if f["object_class"] == "literal":
                obj: Ref | str = f["object"].strip()
            else:
                obj = Ref(f["object_class"], key=key(f["object_class"], f["object"]), label=f["object"].strip())
            gap = None
            if discover and (f["predicate"] == OTHER_P or OTHER_C in (f["subject_class"], f["object_class"])):
                gap = {"relation": (f.get("relation") or "").strip() if f["predicate"] == OTHER_P else f["predicate"],
                       "subject_kind": (f.get("subject_kind") or "").strip() if f["subject_class"] == OTHER_C else f["subject_class"],
                       "object_kind": (f.get("object_kind") or "").strip() if f["object_class"] == OTHER_C
                       else ("literal" if f["object_class"] == "literal" else f["object_class"])}
            cands.append(Candidate(sref, f["predicate"], obj, quote=f["quote"].strip(), origin="s1",
                                   modality=f.get("modality", "unknown"), gap=gap))
        return cands
