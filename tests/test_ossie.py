"""Ossie model to a drafted map (decision 93): the draft loads as a schema and ingests a database. Offline."""

import sqlite3
from pathlib import Path

import yaml

from owler import ossie, query
from owler.config import Config
from owler.connections import Connection
from owler.engine import Engine
from owler.schema import load_schema

MODEL = Path(__file__).parent / "data" / "shop.ossie.yaml"


def test_draft_is_a_valid_schema_that_ingests_the_warehouse(tmp_path):
    text, notes = ossie.draft_yaml(yaml.safe_load(MODEL.read_text()), MODEL.name)
    assert text.startswith("# DRAFT") and any("2 metrics not imported" in n for n in notes)
    assert any("order_lines" in n and "composite" in n for n in notes)
    frag = yaml.safe_load(text)
    assert frag["classes"]["Customer"]["key_pattern"] == "customers/.+"
    assert frag["classes"]["Customer"]["aliases"] == ["clients", "buyers"]     # ai_context synonyms (decision 105)
    assert "clients" not in frag["classes"]["Customer"]["description"]
    assert frag["predicates"]["ordersToCustomers"] == {
        "description": "The Order refers to this Customer (orders.customer_id = customers.id).",
        "domain": "Order", "range": "Customer", "functional": True}
    assert frag["predicates"]["signupDate"]["range"] == "date"
    assert frag["sources"]["customers"]["query"] == \
        "SELECT id, name AS full_name, created_at AS signup_date FROM customers"
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text("version: shop-1\nextends: [core]\n" + text.split("\n", 3)[-1])
    sc = load_schema(dom / "schema.yaml")
    assert {"Customer", "Order", "OrderLine"} <= set(sc.classes)
    db = tmp_path / "shop.sqlite"
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE customers(id TEXT, name TEXT, created_at TEXT);"
                    "INSERT INTO customers VALUES ('c1', 'Acme SA', '2025-02-03');"
                    "CREATE TABLE orders(order_id TEXT, customer_id TEXT, status TEXT);"
                    "INSERT INTO orders VALUES ('o9', 'c1', 'shipped');"
                    "CREATE TABLE order_lines(order_id TEXT, line_no INTEGER);")
    c.commit()
    c.close()
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    conn = Connection(kind="sqlite", path=str(db), name="shop")
    for kind in ("customers", "orders"):
        assert eng.ingest_db(conn, kind)["quarantine_reasons"] == {}
    v = query.entity_view(eng, "orders/o9", "Order")
    got = {(f["predicate"], f["object"]["key"] if isinstance(f["object"], dict) else f["object"]) for f in v["outgoing"]}
    assert got == {("status", "shipped"), ("ordersToCustomers", "customers/c1")}
    eng.close()


def test_draft_from_a_database_catalog(tmp_path):
    import duckdb
    for kind, path in (("sqlite", tmp_path / "c.sqlite"), ("duckdb", tmp_path / "c.duckdb")):
        ddl = ("CREATE TABLE teams(id TEXT PRIMARY KEY, name TEXT);"
               "CREATE TABLE people(handle TEXT PRIMARY KEY, team_id TEXT REFERENCES teams(id), joined DATE);")
        if kind == "sqlite":
            c = sqlite3.connect(path)
            c.executescript(ddl)
            c.commit()
        else:
            c = duckdb.connect(str(path))
            c.execute(ddl)
        c.close()
        model = ossie.from_catalog(Connection(kind=kind, path=str(path), name="c"))
        frag, _ = ossie.draft(model)
        assert frag["predicates"]["peopleTeamId"] == {
            "description": "The People refers to this Team (people.team_id = teams.id).",   # no irregular plurals
            "domain": "People", "range": "Team", "functional": True}, kind
        assert frag["predicates"]["joined"]["range"] == "date", kind
        assert frag["sources"]["people"]["map"][0]["key"] == "people/{handle}"


def test_the_model_file_itself_answers_which_dataset_defines_a_metric(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text("version: sl\nextends: [core, glossary, semantic_layer]\nclasses: {}\n"
                                     "predicates:\n  alsoKnownAs: {domain: [Dataset, DataField, Metric, Concept, "
                                     "Component], range: string}\nsources:\n  model: {format: text, ossie: true}\n")
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    r = eng.ingest_file(MODEL, "model")
    assert r["quarantine_reasons"] == {} and r["accepted"] > 10
    rev = query.entity_view(eng, "revenue", "Metric")
    got = {(f["predicate"], f["object"]["label"] if isinstance(f["object"], dict) else f["object"],
            f["evidence"][0]["quote"]) for f in rev["outgoing"]}
    assert ("expression", "SUM(order_lines.amount)", "expression: {sql: SUM(order_lines.amount)}") in got
    assert any(p == "usesDataset" and o == "order_lines" for p, o, _ in got)
    oc = query.entity_view(eng, "order_count", "Metric")
    assert [(f["predicate"], f["object"]["label"]) for f in oc["outgoing"] if f["predicate"] == "metricOf"] == [
        ("metricOf", "orders")]
    assert query.entity_view(eng, "clients", "Dataset")["entity"]["label"] == "customers"    # a synonym
    assert query.verify(eng)["provenance_completeness"] == 1.0
    eng.close()
