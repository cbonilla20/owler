"""Tabular sources (decisions 80, 81): `map:` rows to facts, database connections, `ingest-db`. Offline."""

import datetime
import decimal
import json
import sqlite3
from pathlib import Path

import pytest

from owler import connections, query, tables
from owler.config import Config
from owler.engine import Engine
from owler.models import Record
from owler.schema import load_schema

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"

MAP = [tables.RowMap.model_validate({
    "class": "Person", "key": "@{handle}", "valid_from": "{joined}",
    "facts": {"name": "{full_name}", "memberOf": {"class": "Team", "key": "team/{team_id}"}}})]


def _rec(row: dict) -> Record:
    return Record("people", Record.canon_json(row), 0, "db:t/people", data=row)


def test_map_turns_a_row_into_facts_with_verbatim_quotes():
    row = {"handle": "lucia", "full_name": "Lucía Fernández", "team_id": "data", "joined": "2025-06-30T09:00:00"}
    rec = _rec(row)
    cands = tables.candidates(MAP, rec)
    assert [(c.subject.key, c.predicate, getattr(c.object, "key", c.object)) for c in cands] == [
        ("@lucia", "name", "Lucía Fernández"), ("@lucia", "memberOf", "team/data")]
    assert all(c.quote in rec.text and c.valid_from == "2025-06-30" for c in cands)   # quotes re-verify
    assert cands[1].quote == '"team_id": "data"'


def test_map_skips_a_fact_whose_column_is_empty():
    cands = tables.candidates(MAP, _rec({"handle": "x", "full_name": "X", "team_id": None, "joined": ""}))
    assert [c.predicate for c in cands] == ["name"] and cands[0].valid_from is None
    assert tables.candidates(MAP, _rec({"handle": "", "full_name": "X"})) == []        # no subject, no facts


def test_schema_rejects_a_wrong_map():
    sc = load_schema(DOMAIN / "schema.yaml")
    bad = [tables.RowMap.model_validate(m) for m in (
        {"class": "Nope", "key": "{a}"},
        {"class": "Person", "key": "@{a}", "facts": {"ownedBy": {"class": "Team", "key": "team/{t}"}}},
        {"class": "Person", "key": "@{a}", "facts": {"memberOf": "{t}"}},
        {"class": "Component", "key": "{a}"})]
    errs = tables.check(bad, sc, "s")
    assert any("class Nope undefined" in e for e in errs)
    assert any("ownedBy does not apply to Person" in e for e in errs)
    assert any("memberOf links to" in e for e in errs)
    assert any("Component has no key_pattern" in e for e in errs)


def test_sqlite_is_read_only_and_snapshots_are_canonical(tmp_path):
    p = tmp_path / "t.sqlite"
    db = sqlite3.connect(p)
    db.executescript("CREATE TABLE t(a INTEGER, b TEXT, c REAL); INSERT INTO t VALUES (2,'é',1.5),(1,NULL,NULL);")
    db.commit()
    db.close()
    conn = connections.resolve(str(p))                       # a database file by path
    assert conn.kind == "sqlite"
    rows = connections.fetch(conn, "SELECT * FROM t")
    with pytest.raises(sqlite3.OperationalError):
        connections.fetch(conn, "INSERT INTO t VALUES (3,'x',0)")
    snap = connections.snapshot(rows)
    assert snap == connections.snapshot(list(reversed(rows)))   # same data, same bytes, whatever the order
    assert snap.decode().splitlines()[0] == json.dumps({"a": 1, "b": None, "c": None}, sort_keys=True)


def test_duckdb_file_and_connections_profile(tmp_path, monkeypatch):
    import duckdb
    p = tmp_path / "w.duckdb"
    d = duckdb.connect(str(p))
    d.execute("CREATE TABLE s AS SELECT 1 AS id, DATE '2025-01-02' AS day, 1.25::DECIMAL(4,2) AS amount")
    d.close()
    prof = tmp_path / "connections.yaml"
    prof.write_text(f"version: 1\nconnections:\n  wh: {{kind: duckdb, path: {p}}}\n  pg: {{kind: postgres, dsn_env: OWLER_TEST_DSN}}\n")
    monkeypatch.setenv("OWLER_CONNECTIONS", str(prof))
    monkeypatch.delenv("OWLER_TEST_DSN", raising=False)
    assert connections.fetch(connections.resolve("wh"), "SELECT * FROM s") == [
        {"id": 1, "day": datetime.date(2025, 1, 2), "amount": decimal.Decimal("1.25")}]
    assert connections.snapshot(connections.fetch(connections.resolve("wh"), "SELECT * FROM s")) == \
        b'{"amount": 1.25, "day": "2025-01-02", "id": 1}\n'
    with pytest.raises(RuntimeError, match="OWLER_TEST_DSN is not set"):
        connections.resolve("pg").dsn()
    with pytest.raises(ValueError, match="no connection 'nope'"):
        connections.resolve("nope")
    prof.write_text("version: 1\nconnections:\n  pg: {kind: postgres, dsn: 'postgresql://u:secret@h/db'}\n")
    with pytest.raises(ValueError, match="dsn"):                # credentials never in the file
        connections.load()


def test_golden_store_holds_the_tables_and_joins_them_with_prose(golden_store):
    eng = Engine(Config.load(golden_store, DOMAIN), read_only=True, decision=False)
    try:
        view = query.entity_view(eng, "team/data", "Team")
        assert any(o["predicate"] == "ledBy" for o in view["outgoing"])
        srcs = {r["uri"] for r in eng.conn.execute("SELECT uri FROM source WHERE uri LIKE 'db:%'").fetchall()}
        assert srcs == {"db:team/teams", "db:team/people", "db:team/ownership"}
        assert query.verify(eng)["provenance_completeness"] == 1.0
    finally:
        eng.close()


def test_ingest_db_is_idempotent_and_new_data_is_a_new_source(golden_copy, tmp_path):
    from owler import reference
    eng = Engine(Config.load(golden_copy, DOMAIN), replay_only=True, decision=False)
    try:
        conn = reference.team_db(DOMAIN, tmp_path)
        assert eng.ingest_db(conn, "ownership")["status"] == "unchanged"
        db = sqlite3.connect(conn.path)
        db.execute("INSERT INTO ownership VALUES ('Search index', 'data', '2025-09-01')")
        db.commit()
        db.close()
        r = eng.ingest_db(conn, "ownership")
        assert r["status"] == "ingested" and r["rows"] == 13 and r["accepted"] >= 1
        with pytest.raises(ValueError, match="not a `format: sql` source"):
            eng.ingest_db(conn, "adr")
    finally:
        eng.close()
