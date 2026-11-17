"""Verb metadata (decision 83): inverse names, cardinality on both ends, the reason a verb exists. Offline."""

import json

import pytest

from owler import contradictions, query
from owler.config import Config
from owler.engine import Engine
from owler.schema import load_schema

SCHEMA = """version: v1
extends: [core]
classes:
  Box: {description: a box, key_pattern: 'box/[a-z]+', key_case: keep}
  Item: {description: an item, key_pattern: 'item/[a-z]+', key_case: keep}
predicates:
  holds:
    description: the box holds the item
    domain: Box
    range: Item
    inverse: heldBy
    cardinality: {subjects: one}
    reason: an item is in one box at a time
sources:
  boxes:
    format: csv
    map:
      - class: Box
        key: 'box/{box}'
        facts: {holds: {class: Item, key: 'item/{item}'}}
"""


def _domain(tmp_path, schema=SCHEMA):
    d = tmp_path / "dom"
    d.mkdir(parents=True)
    (d / "schema.yaml").write_text(schema)
    return d


def _cfg(tmp_path, dom):
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    return cfg


def test_schema_validates_verb_metadata(tmp_path):
    sc = load_schema(_domain(tmp_path) / "schema.yaml")
    assert sc.predicates["holds"].one_subject() and not sc.predicates["holds"].one_object()
    assert sc.predicates["partOf"].inverse == "hasPart" and sc.predicates["partOf"].reason   # core verbs say why
    for bad, msg in ((SCHEMA.replace("inverse: heldBy", "inverse: partOf"), "already a predicate"),
                     (SCHEMA.replace("inverse: heldBy", "inverse: 'held by'"), "must be a name"),
                     (SCHEMA.replace("cardinality: {subjects: one}", "cardinality: {objects: many}\n    functional: true"),
                      "contradicts")):
        with pytest.raises(ValueError, match=msg):
            load_schema(_domain(tmp_path / msg.replace(" ", "_"), bad) / "schema.yaml")


def test_gate_refuses_a_second_subject_and_the_entity_view_names_the_inverse(tmp_path):
    dom = _domain(tmp_path)
    data = tmp_path / "boxes.csv"
    data.write_text("box,item\nred,apple\nblue,apple\nblue,pear\n")
    eng = Engine(_cfg(tmp_path, dom), replay_only=True, decision=False)
    r = eng.ingest_file(data, "boxes")
    assert r["accepted"] == 2 and r["quarantined"] >= 1, r      # apple cannot be in both boxes
    reasons = [json.loads(p["payload"]).get("reason", "") for p in
               eng.conn.execute("SELECT payload FROM proposal WHERE kind='quarantine'").fetchall()]
    assert any(x.startswith("conflict") and "inversePath" in x for x in reasons), reasons
    view = query.entity_view(eng, "item/apple", "Item")
    assert [(i["predicate"], i["inverse"], i["subject"]["key"]) for i in view["incoming"]] == [
        ("holds", "heldBy", "box/red")]
    eng.close()


def test_full_check_and_contradictions_find_two_subjects(tmp_path):
    dom = _domain(tmp_path)
    data = tmp_path / "boxes.csv"
    data.write_text("box,item\nred,apple\nblue,apple\n")
    loose = _domain(tmp_path / "loose", SCHEMA.replace("    cardinality: {subjects: one}\n", ""))
    eng = Engine(_cfg(tmp_path, loose), replay_only=True, decision=False)
    assert eng.ingest_file(data, "boxes")["accepted"] == 2      # the rule did not exist yet
    eng.close()
    eng = Engine(_cfg(tmp_path, dom), replay_only=True, decision=False)   # the schema tightens afterwards
    r = query.graph_check(eng, save=False)
    assert not r["conforms"] and r["by_kind"] == {"conflict": 1}, r
    assert r["results"][0]["predicate"] == "holds" and r["results"][0]["constraint"] == "InverseMaxCount"
    c = contradictions.find(eng)
    assert c["by_kind"].get("one_subject_conflict") == 1
    assert {v["subject"] for v in c["results"][0]["values"]} == {"Box:box/red", "Box:box/blue"}
    eng.close()


def test_an_inherited_inverse_yields_to_a_domain_predicate(tmp_path):
    d = _domain(tmp_path / "y", "version: y\nextends: [core, operations]\nclasses: {}\npredicates:\n"
                               "  hasStep: {domain: Process, range: Process}\n")
    sc = load_schema(d / "schema.yaml")
    assert sc.predicates["stepOf"].inverse is None and sc.predicates["hasStep"].ranges() == ["Process"]
    assert sc.predicates["partOf"].inverse == "hasPart"
