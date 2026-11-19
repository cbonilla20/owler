"""Schema additions from the ontology-spec comparison (decision 105): aliases on classes and predicates, typed literal
ranges, unique literal values, a JSON Schema for schema.yaml, a schema id and name, and same_as as a list. Offline."""

import json

import pytest
from rdflib import URIRef
from typer.testing import CliRunner

from owler import contradictions, query
from owler.config import Config
from owler.engine import Engine
from owler.s1 import schema_card
from owler.schema import JSON_SCHEMA, json_schema, load_schema, to_shacl

SCHEMA = """version: v1
id: people-demo
name: People demo
classes:
  Person:
    description: a person
    key_pattern: 'p/[a-z]+'
    key_case: keep
    aliases: [human, {text: persona, lang: es}, {text: people_tbl, code: true}]
predicates:
  email:
    description: the person's email address
    aliases: [mail]
    domain: Person
    range: string
    cardinality: {subjects: one}
  age: {description: age in years, domain: Person, range: integer, functional: true}
  height: {description: height in metres, domain: Person, range: float}
  active: {description: whether the account is active, domain: Person, range: boolean}
  seenAt: {description: last seen, domain: Person, range: datetime}
  title:
    description: the person's title
    domain: Person
    range: string
    same_as: [dcterms:title, schema:name]
sources:
  people:
    format: csv
    map:
      - class: Person
        key: 'p/{who}'
        facts: {email: '{email}', age: '{age}', height: '{height}', active: '{active}', seenAt: '{seen}',
                title: '{title}'}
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


def _reasons(eng):
    return [json.loads(p["payload"]).get("reason", "") for p in
            eng.conn.execute("SELECT payload FROM proposal WHERE kind='quarantine'").fetchall()]


def test_aliases_reach_the_card_only_when_given(tmp_path):
    sc = load_schema(_domain(tmp_path) / "schema.yaml")
    assert (sc.id, sc.name) == ("people-demo", "People demo")
    card = schema_card(sc, ["email"])
    assert "- Person (id pattern p/[a-z]+) (also called human, persona, people_tbl): a person" in card
    plain = load_schema(_domain(tmp_path / "plain", "version: v1\nclasses: {A: {description: an a}}\npredicates:\n"
                                                    "  rel: {description: r, domain: A, range: A, s1: true}\n")
                        / "schema.yaml")
    assert schema_card(plain) == "Classes:\n- A: an a\nPredicates:\n- rel: A -> A: r"   # unchanged without aliases


@pytest.mark.parametrize("edit, msg", [
    (("aliases: [mail]", "aliases: [age]"), "is the name of predicate age"),
    (("aliases: [mail]", "aliases: ['  ']"), "empty alias"),
    (("id: people-demo", "id: People Demo"), "schema id"),
    (("range: integer", "range: [integer, Person]"), "mixes literal types and classes"),
    (("range: boolean}", "range: boolean, enum: ['yes']}"), "enum value 'yes' is not a boolean"),
    (("same_as: [dcterms:title, schema:name]", "same_as: [dcterms:title, foo:bar]"), "same_as 'foo:bar'"),
])
def test_schema_refuses(tmp_path, edit, msg):
    with pytest.raises(ValueError, match=msg):
        load_schema(_domain(tmp_path, SCHEMA.replace(*edit)) / "schema.yaml")


def test_typed_literals_are_checked_at_the_gate_and_in_shacl(tmp_path):
    shapes = to_shacl(load_schema(_domain(tmp_path / "s") / "schema.yaml")).serialize(format="turtle")
    assert "^[+-]?\\\\d+$" in shapes and "^(true|false)$" in shapes
    data = tmp_path / "people.csv"
    data.write_text("who,email,age,height,active,seen,title\n"
                    "ann,ann@x.org,41,1.68,true,2026-11-19T10:30:00Z,Dr\n"
                    "bob,bob@x.org,forty,tall,yes,yesterday,Mr\n")
    eng = Engine(_cfg(tmp_path, _domain(tmp_path)), replay_only=True, decision=False)
    r = eng.ingest_file(data, "people")
    assert r["accepted"] == 8, r                          # ann's six facts, bob's email and title
    reasons = " | ".join(_reasons(eng))
    for bad in ("'forty' is not an integer", "'tall' is not a float", "'yes' is not a boolean",
                "'yesterday' is not a datetime"):
        assert bad in reasons, reasons
    eng.close()


def test_a_unique_literal_refuses_a_second_subject(tmp_path):
    data = tmp_path / "people.csv"
    data.write_text("who,email,age,height,active,seen,title\nann,same@x.org,1,1,true,2026-01-01 00:00,a\n"
                    "bob,same@x.org,2,2,false,2026-01-02 00:00,b\n")
    eng = Engine(_cfg(tmp_path, _domain(tmp_path)), replay_only=True, decision=False)
    eng.ingest_file(data, "people")
    owners = eng.conn.execute("SELECT subject FROM assertion WHERE predicate='email' AND status='accepted'").fetchall()
    assert len(owners) == 1
    assert any(x.startswith("conflict") and "inversePath" in x for x in _reasons(eng)), _reasons(eng)
    eng.close()


def test_check_graph_and_contradictions_find_a_shared_unique_value(tmp_path):
    data = tmp_path / "people.csv"
    data.write_text("who,email,age,height,active,seen,title\nann,same@x.org,1,1,true,2026-01-01,a\n"
                    "bob,same@x.org,2,2,false,2026-01-02,b\n")
    loose = _domain(tmp_path / "loose", SCHEMA.replace("    cardinality: {subjects: one}\n", ""))
    eng = Engine(_cfg(tmp_path, loose), replay_only=True, decision=False)
    eng.ingest_file(data, "people")
    eng.close()
    eng = Engine(_cfg(tmp_path, _domain(tmp_path)), replay_only=True, decision=False)   # email becomes unique
    r = query.graph_check(eng, save=False)
    assert [(x["predicate"], x["constraint"]) for x in r["results"]] == [("email", "InverseMaxCount")], r
    c = contradictions.find(eng)
    assert c["by_kind"].get("one_subject_conflict") == 1
    assert c["results"][0]["object"] == "same@x.org"
    eng.close()


def test_same_as_list_projects_every_mapped_property(tmp_path):
    data = tmp_path / "people.csv"
    data.write_text("who,email,age,height,active,seen,title\nann,a@x.org,1,1,true,2026-01-01,Dr\n")
    eng = Engine(_cfg(tmp_path, _domain(tmp_path)), replay_only=True, decision=False)
    eng.ingest_file(data, "people")
    preds = {str(p) for _, p, _ in query.projection(eng)}
    assert {"http://purl.org/dc/terms/title", "https://schema.org/name"} <= preds
    assert URIRef("https://owler.dev/o/title") in {p for _, p, _ in query.projection(eng)}
    eng.close()


def test_the_shipped_json_schema_is_current_and_accepts_the_examples(tmp_path):
    assert json.loads(JSON_SCHEMA.read_text()) == json_schema(), \
        "schemas/schema.json is stale: run `owler schema --json-schema > src/owler/schemas/schema.json`"
    jsonschema = pytest.importorskip("jsonschema")
    import yaml
    v = jsonschema.Draft202012Validator(json_schema())
    assert not list(v.iter_errors(yaml.safe_load(SCHEMA)))
    assert list(v.iter_errors({"version": "v1", "predicates": {"p": {"domain": "A"}}}))   # range missing
    from owler.cli import app
    out = CliRunner().invoke(app, ["schema", "--json-schema"])
    assert out.exit_code == 0 and json.loads(out.output)["title"] == "Owler schema.yaml"
