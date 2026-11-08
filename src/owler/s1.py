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


def schema_card(schema: Schema) -> str:
    lines = ["Classes:"]
    for c, d in schema.classes.items():
        kp = f" (id pattern {d.key_pattern})" if d.key_pattern else ""
        lines.append(f"- {c}{kp}: {d.description}")
    lines.append("Predicates:")
    for p, d in schema.predicates.items():
        if d.s1:
            lines.append(f"- {p}: {'|'.join(d.domains())} -> {'|'.join(d.ranges())}: {d.description}")
    return "\n".join(lines)


def output_schema(schema: Schema) -> dict:
    preds = [p for p, d in schema.predicates.items() if d.s1]
    classes = list(schema.classes) + ["literal"]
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


class S1Extractor:
    def __init__(self, llm: LLM, schema: Schema):
        self.llm, self.schema = llm, schema
        self.bad_outputs = 0
        self.card = schema_card(schema)
        self.out_schema = output_schema(schema)
        self.has_preds = bool(self.out_schema["properties"]["facts"]["items"]["properties"]["predicate"]["enum"])

    def extract(self, text: str, doc_entity: Ref | None) -> list[Candidate]:
        if not self.has_preds or not text.strip():
            return []
        doc = f"This document is about {doc_entity.cls} {doc_entity.display}.\n" if doc_entity else ""
        user = f"{self.card}\n\n{doc}Text:\n{text[:3500]}"
        try:
            res = self.llm.chat_json(SYSTEM, user, self.out_schema, name="facts")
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
