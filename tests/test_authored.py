"""Curated and extracted side by side (decision 91): authored YAML entries, conflicts to review, one representation."""

import json

from owler import query
from owler.config import Config
from owler.engine import Engine

SCHEMA = """version: a1
extends: [core]
classes:
  Team: {description: a team, key_pattern: 'team/[a-z]+', key_case: lower}
predicates:
  ownedBy: {description: owner, domain: Component, range: Team, functional: true}
  runbook: {description: where its runbook is, domain: Component, range: string}
sources:
  curated:
    format: yaml
    authored: true
    map:
      - class: Component
        label: "{name}"
        facts: {ownedBy: {class: Team, key: "team/{team}"}}
  inventory:
    format: csv
    map:
      - class: Component
        label: "{name}"
        facts: {ownedBy: {class: Team, key: "team/{team}"}, runbook: "{runbook}"}
"""
CURATED = """# reviewed by the platform team on 2026-11-01
components:
  - name: Search
    team: core
  - name: Billing
    team: money
"""


def _eng(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    return Engine(cfg, replay_only=True, decision=False)


def _owner(eng, name):
    v = query.entity_view(eng, name, "Component")
    return [(f["object"]["key"], f["origin"]) for f in v["outgoing"] if f["predicate"] == "ownedBy"]


def test_authored_wins_in_either_order_and_conflicts_go_to_review(tmp_path):
    (tmp_path / "curated.yaml").write_text(CURATED)
    (tmp_path / "inventory.csv").write_text("name,team,runbook\nSearch,ops,docs/search.md\nBilling,money,Billing\n"
                                            "Gateway,ops,\n")
    eng = _eng(tmp_path)
    eng.ingest_file(tmp_path / "inventory.csv", "inventory")              # extracted first
    assert _owner(eng, "Search") == [("team/ops", "s0")]
    r = eng.ingest_file(tmp_path / "curated.yaml", "curated")
    assert r["accepted"] == 1 and r["displaced_by_authored"] == 1          # Billing: same fact, now authored
    assert _owner(eng, "Billing") == [("team/money", "authored")]
    assert _owner(eng, "Search") == [("team/core", "authored")] and _owner(eng, "Gateway") == [("team/ops", "s0")]
    props = [json.loads(p["payload"]) for p in eng.conn.execute(
        "SELECT payload FROM proposal WHERE kind='quarantine'").fetchall()]
    assert [(p["reason"], p["object"]["key"]) for p in props] == [("contradicts_authored", "team/ops")]
    assert query.verify(eng)["provenance_completeness"] == 1.0              # YAML quotes re-verify
    (tmp_path / "inventory.csv").write_text("name,team,runbook\nSearch,infra,\n")
    r = eng.ingest_file(tmp_path / "inventory.csv", "inventory")           # extracted after: refused
    assert r["quarantine_reasons"] == {"contradicts_authored": 1}
    assert _owner(eng, "Search") == [("team/core", "authored")]
    assert query.one_representation(eng) == []          # Billing's runbook "Billing" names Billing itself
    eng.close()


def test_one_representation_flags_a_literal_naming_another_entity(tmp_path):
    (tmp_path / "inventory.csv").write_text("name,team,runbook\nSearch,ops,Gateway\nGateway,ops,docs/gw.md\n")
    eng = _eng(tmp_path)
    eng.ingest_file(tmp_path / "inventory.csv", "inventory")
    flagged = query.one_representation(eng)
    assert [(f["entity"]["label"], f["predicate"], f["names"]["label"]) for f in flagged] == [
        ("Search", "runbook", "Gateway")]
    assert query.graph_check(eng, save=False)["by_kind"] == {"literal_names_entity": 1}
    eng.close()
