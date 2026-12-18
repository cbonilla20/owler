"""A redefined pack verb keeps the pack's reading (decision 100), Thing ranges (101), section context (102)."""

import pytest

from owler.config import Config
from owler.engine import Engine
from owler.s1 import schema_card
from owler.s2 import Gate
from owler.schema import load_schema, to_shacl
from owler.sources import section_path

DOMAIN = """version: f1
extends: [core, operations]
classes:
  DomainObject: {description: a business object}
predicates:
  performs:
    description: The component executes the process.
    domain: Component
    range: Process
    s1: true
"""


def _load(tmp_path, body):
    (tmp_path / "schema.yaml").write_text(body)
    return load_schema(tmp_path / "schema.yaml")


def test_redefined_pack_verb_keeps_both_readings(tmp_path):
    p = _load(tmp_path, DOMAIN).predicates["performs"]
    assert p.domains() == ["Component", "Role"] and p.ranges() == ["Process", "Step"]
    assert p.description.startswith("The component executes the process. Also: The role carries out")


def test_replace_keeps_only_the_domain_definition(tmp_path):
    p = _load(tmp_path, DOMAIN.replace("    s1: true\n", "    s1: true\n    replace: true\n")).predicates["performs"]
    assert p.domains() == ["Component"] and p.ranges() == ["Process"]
    assert p.description == "The component executes the process."


def test_a_redefinition_that_already_covers_the_pack_is_unchanged(tmp_path):
    body = DOMAIN.replace("domain: Component", "domain: [Component, Role]").replace("range: Process",
                                                                                     "range: [Process, Step]")
    assert _load(tmp_path, body).predicates["performs"].description == "The component executes the process."


def test_thing_range_accepts_any_class_and_is_reserved(tmp_path):
    sc = _load(tmp_path, DOMAIN)
    assert sc.predicates["governs"].ranges() == ["Thing"]
    gate = Gate.__new__(Gate)
    gate.schema = sc
    assert gate.structural("Rule", "governs", "DomainObject", None) == []
    assert gate.structural("Process", "governs", "DomainObject", None)              # the domain still holds
    to_shacl(sc)                                                                    # no sh:class for Thing
    card = schema_card(sc, ["governs"])
    assert "- Thing: any of the classes above" in card and "- DomainObject" in card
    with pytest.raises(ValueError, match="reserved"):
        _load(tmp_path, DOMAIN.replace("DomainObject:", "Thing:"))


def test_section_path():
    t = "# Doc\n\nintro\n\n## Review and apply\n\nx\n\n```\n# not a heading\n```\n### Apply\n\nbody\n\n## Other\n"
    assert section_path(t, t.index("### Apply")) == ["Doc", "Review and apply"]
    assert section_path(t, t.index("body")) == ["Doc", "Review and apply", "Apply"]
    assert section_path(t, t.index("## Other")) == ["Doc"]
    assert section_path(t, 0) == []


def test_sections_reach_the_extractor_only_when_asked(tmp_path, monkeypatch):
    dom = tmp_path / "dom"
    dom.mkdir()
    src = "  docs: {format: markdown, s1: [stageOf]%s}\n"
    seen = []

    def fake(self, text, doc, preds=None, discover=False, context=""):
        seen.append(context)
        return []

    monkeypatch.setattr("owler.s1.S1Extractor.extract", fake)
    md = tmp_path / "flow.md"
    md.write_text("# Flows\n\n## Review and apply\n\nThe cycle.\n\n### Apply\n\nPush the changes.\n")
    for flag, want in (("", ["", "", ""]), (", sections: true", ["", "Flows", "Flows > Review and apply"])):
        (dom / "schema.yaml").write_text(DOMAIN + "sources:\n" + src % flag)
        cfg = Config.load(tmp_path / f"home{len(flag)}", dom)
        cfg.embed_provider, cfg.embed_dim = "hash", 64
        eng = Engine(cfg, replay_only=True, decision=False)
        seen.clear()
        eng.ingest_file(md, "docs")
        assert seen == want
        eng.close()
    (dom / "schema.yaml").write_text(DOMAIN + "sources:\n  t: {format: csv, sections: true}\n")
    with pytest.raises(ValueError, match="sections: true needs a markdown format"):
        load_schema(dom / "schema.yaml")
