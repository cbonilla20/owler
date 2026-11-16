"""Drift against the sources' current state (decision 88). Offline: a file source, a table, an old store."""

import json
import sqlite3
from pathlib import Path

from owler import drift
from owler.config import Config
from owler.connections import Connection
from owler.engine import Engine

OPS = Path(__file__).resolve().parents[1] / "examples" / "operations-mini"
DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"


def _engine(tmp_path, dom=OPS):
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    return Engine(cfg, replay_only=True, decision=False)


def test_file_drift_lists_lost_facts_and_new_sections(tmp_path):
    work = tmp_path / "runbooks.md"
    work.write_text((OPS / "data" / "runbooks.md").read_text())
    eng = _engine(tmp_path)
    eng.ingest_file(work, "runbooks")
    assert drift.check(eng)["results"][0]["status"] == "unchanged"
    text = work.read_text().replace("3. Tag the release commit.", "3. Tag the release commit and sign it.")
    work.write_text(text + "\n## Process: Rotate keys\n\n1. Revoke the old key.\n")
    r = drift.check(eng)
    res = r["results"][0]
    assert r["drifted"] == 1 and res["status"] == "changed" and res["new_items"] >= 1
    assert {(f["predicate"], f["quote"]) for f in res["facts_gone_list"]} >= {("position", "3. Tag the release commit.")}
    assert any("Rotate keys" in t for t in res["new_items_list"])
    work.unlink()
    assert drift.check(eng)["results"][0]["status"] == "gone"
    eng.close()


def test_table_drift_and_stores_without_origin(tmp_path):
    db = tmp_path / "team.sqlite"
    c = sqlite3.connect(db)
    c.executescript((DOMAIN / "data" / "team.sql").read_text())
    c.commit()
    eng = _engine(tmp_path, DOMAIN)
    conn = Connection(kind="sqlite", path=str(db), name="team")
    eng.ingest_db(conn, "teams")
    assert drift.check(eng)["results"][0]["status"] == "unchanged"
    lead = c.execute("SELECT team_id, lead FROM teams ORDER BY team_id LIMIT 1").fetchone()
    c.execute("UPDATE teams SET lead='nobody' WHERE team_id=?", (lead[0],))
    c.commit()
    c.close()
    res = drift.check(eng)["results"][0]
    assert res["status"] == "changed" and res["new_items"] == 1
    assert [f["predicate"] for f in res["facts_gone_list"]] == ["ledBy"]
    # a store from before origins were recorded: no origin, unless --root says where `file:` sources are
    f = tmp_path / "rules.csv"
    f.write_text((OPS / "data" / "rules.csv").read_text())
    eng2 = _engine(tmp_path / "old")
    eng2.ingest_file(f, "rules")
    for r in eng2.conn.execute("SELECT id, params FROM run").fetchall():
        p = json.loads(r["params"])
        p.pop("origin")
        eng2.conn.execute("UPDATE run SET params=? WHERE id=?", (json.dumps(p), r["id"]))
    assert drift.check(eng2)["results"][0]["status"] == "no_origin"
    assert drift.check(eng2, root=tmp_path)["results"][0]["status"] == "unchanged"
    eng.close()
    eng2.close()
