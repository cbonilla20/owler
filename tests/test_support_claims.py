"""The support check asks about a readable claim, and a predicate can set its own threshold (decision 64)."""

from owler.config import Config
from owler.engine import Engine
from owler.schema import PredicateDef

SCHEMA = """version: t1
extends: [core]
classes: {}
predicates:
  definition:
    domain: [Component]
    range: string
    s1: true
    support_min: 0.9
sources:
  doc:
    format: markdown
    s1: true
"""

TEXT = "# Notes\n\nThe API server depends on the Page cache.\n\nPage cache: Library\n"


class Stub:
    """A categorizer that says P(yes)=0.8 to everything and records the questions."""
    available = True

    def __init__(self):
        self.asked = []

    def decide(self, state, questions):
        self.asked += [q["instructions"] for q in questions.values()]
        return {k: {"noul": 0.8} for k in questions}


def stub_llm(system, user, schema, name="out"):
    return {"facts": [
        {"subject_class": "Component", "subject": "API server", "predicate": "dependsOn", "object_class": "Component",
         "object": "Page cache", "modality": "factual", "quote": "The API server depends on the Page cache."},
        {"subject_class": "Component", "subject": "Page cache", "predicate": "definition", "object_class": "literal",
         "object": "Library", "modality": "factual", "quote": "Page cache: Library"}]}


def test_default_claims_read_as_sentences():
    p = PredicateDef(domain="Component", range="string")
    assert p.sentence("definition", "Hasura", "GraphQL API") == 'the definition of Hasura is "GraphQL API"'
    assert PredicateDef(domain="A", range="B").sentence("writesTo", "Job", "orders") == "Job writes to orders"
    assert PredicateDef(domain="A", range="B", verb="{s} feeds {o}").sentence("x", "a", "b") == "a feeds b"


def test_support_min_out_of_range_is_a_schema_error(tmp_path):
    (tmp_path / "schema.yaml").write_text(SCHEMA.replace("support_min: 0.9", "support_min: 1.5"))
    import pytest

    from owler.schema import load_schema
    with pytest.raises(ValueError, match="support_min"):
        load_schema(tmp_path / "schema.yaml")


def test_per_predicate_threshold_refuses_what_the_engine_threshold_would_accept(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    cat = Stub()
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256), categorizer=cat)
    eng.cfg.save()
    eng.llm.chat_json = stub_llm
    try:
        eng.ingest_bytes(TEXT.encode(), "file:notes.md", "doc")
        live = {r["predicate"] for r in eng.conn.execute(
            "SELECT predicate FROM assertion WHERE status='accepted'").fetchall()}
        assert live == {"dependsOn"}                         # 0.8 >= engine's 0.5, but < definition's 0.9
        assert 'Does the text state that the definition of Page cache is "Library"?' in cat.asked
        refused = [str(dict(r)) for r in eng.conn.execute("SELECT * FROM proposal").fetchall()]
        assert any("low_support" in r for r in refused)
        # a reviewer may still accept it: the waiver beats the per-predicate threshold too (it used to refuse again)
        from owler import query, review
        pid = next(p["id"] for p in query.proposals(eng, "pending") if p.get("reason") == "low_support")
        assert review.accept(eng, pid, "t", "the text does define it")["status"] == "accepted"
        assert eng.support_waived is False
    finally:
        eng.close()


class Refuses(Stub):
    """Refuses the question about one fact, as a model does on an over-long chunk."""

    def decide(self, state, questions):
        return {k: ({"error": "max_length_exceeded"} if "definition" in q["instructions"] else {"noul": 0.8})
                for k, q in questions.items()}


def test_a_refused_support_question_skips_the_check(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256), categorizer=Refuses())
    eng.cfg.save()
    eng.llm.chat_json = stub_llm
    try:
        r = eng.ingest_bytes(TEXT.encode(), "file:notes.md", "doc")
        live = {r["predicate"] for r in eng.conn.execute(
            "SELECT predicate FROM assertion WHERE status='accepted'").fetchall()}
        assert live == {"dependsOn", "definition"}          # not refused as low support, as with no categorizer
        assert r.get("support_check_skipped") == 1
    finally:
        eng.close()
