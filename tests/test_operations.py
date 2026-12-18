"""Operations pack and ordered steps (decision 84): parser, schema checks, the operations-mini reference. Offline."""

from pathlib import Path

import pytest

from owler import steps
from owler.config import Config
from owler.engine import Engine
from owler.evaluate import evaluate
from owler.schema import load_schema

OPS = Path(__file__).resolve().parents[1] / "examples" / "operations-mini"


def test_parser_reads_only_procedures_and_keeps_order():
    text = ("# Runbooks\n\n## Procedure - Onboard a hire\n\n1. Create the account.\n   With the HR id.\n"
            "### Notes\nkept inside\n2. **Grant** access\n4. Gap: no precedes from 2\n\n"
            "```\n1. not a step (code)\n```\n## Other list\n1. not a step\n")
    fs = steps.facts(text)
    got = [(f.subject[1], f.predicate, f.object if isinstance(f.object, str) else f.object[1]) for f in fs]
    assert ("Onboard a hire / 1. Create the account", "stepOf", "Onboard a hire") in got
    assert ("Onboard a hire / 1. Create the account", "precedes", "Onboard a hire / 2. Grant access") in got
    assert not any(p == "precedes" and o.endswith("Gap: no precedes from 2") for _, p, o in got)
    assert not any("not a step" in s for s, _, _ in got)
    assert all(text[f.pos:f.pos + len(f.quote)] == f.quote for f in fs)          # quotes are verbatim lines
    own = steps.facts("## Playbook: Rotate keys\n1. Revoke\n", r"^playbook:\s*(?P<name>.+)$")
    assert own[0].object == ("Process", "Rotate keys")


def test_schema_needs_the_pack_and_a_named_group(tmp_path):
    for body, msg in (("extends: [core]\nsources: {r: {format: markdown, steps: true}}", "add extends: \\[operations\\]"),
                      ("extends: [core, operations]\nsources: {r: {format: markdown, steps: {heading: 'x'}}}",
                       "needs a \\(\\?P<name>"),
                      ("extends: [core, operations]\nsources: {r: {format: csv, steps: true}}", "needs a prose format")):
        (tmp_path / "schema.yaml").write_text(f"version: t\nclasses: {{}}\npredicates: {{}}\n{body}\n")
        with pytest.raises(ValueError, match=msg):
            load_schema(tmp_path / "schema.yaml")
    sc = load_schema(OPS / "schema.yaml")
    assert sc.ancestors("System") == ["System", "Component", "Thing"] and sc.predicates["precedes"].one_subject()


def test_operations_reference_is_complete(tmp_path):
    cfg = Config.load(tmp_path / "home", OPS)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    for kind in ("runbooks", "roles", "rules", "systems"):
        f = next((OPS / "data").glob(f"{kind}.*"))
        assert eng.ingest_file(f, kind)["quarantine_reasons"] == {}
    r = evaluate(eng, OPS / "gold.yaml")
    assert (r["s0_recall"], r["provenance_completeness"], r["cq_coverage"]) == (1.0, 1.0, 1.0), r
    eng.close()
