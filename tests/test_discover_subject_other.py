"""Decision 77: in discovery mode the subject may be class 'Other' too (its kind goes to the gap). Offline."""

from pathlib import Path

from owler import s1 as S1
from owler.schema import load_schema

GOLD = Path(__file__).parent.parent / "examples" / "software-gold50"


class _LLM:
    def __init__(self, answer):
        self.answer = answer

    def chat_json(self, system, user, schema, name="out"):
        return self.answer


def test_subject_other_only_in_discovery_and_its_kind_reaches_the_gap():
    schema = load_schema(GOLD / "schema.yaml")
    assert "Other" in S1.output_schema(schema, discover=True)["properties"]["facts"]["items"]["properties"][
        "subject_class"]["enum"]
    assert "Other" not in S1.output_schema(schema)["properties"]["facts"]["items"]["properties"][
        "subject_class"]["enum"]
    fact = {"subject_class": "Other", "subject": "Weekly review", "predicate": "other", "object_class": "Component",
            "object": "Optimizer", "modality": "factual", "quote": "The weekly review triggers the Optimizer.",
            "relation": "triggers", "subject_kind": "process", "object_kind": ""}
    ex = S1.S1Extractor(_LLM({"facts": [fact]}), schema)
    [c] = ex.extract("The weekly review triggers the Optimizer.", None, None, discover=True)
    assert c.gap == {"relation": "triggers", "subject_kind": "process", "object_kind": "Component"}
