"""One name, one thing (decision 103): S1 entities filed under two classes merge into the best supported one."""

from owler.config import Config
from owler.consolidate import plan, run
from owler.engine import Engine

SCHEMA = """version: c1
extends: [core]
classes:
  DomainObject: {description: a business object}
  Field: {description: a column of a table}
predicates:
  note: {description: a note, domain: [DomainObject, Component, Field], range: string}
  storedIn: {description: where it is kept, domain: [DomainObject, Component], range: Component}
sources:
  objs:
    format: csv
    map: [{class: DomainObject, label: "{name}", facts: {note: "{note}", storedIn: {class: Component, label: "{store}"}}}]
  comps:
    format: csv
    map: [{class: Component, label: "{name}", facts: {note: "{note}"}}]
  parts:
    format: csv
    map: [{class: Component, label: "{name}", facts: {partOf: {class: Component, label: "{parent}"}}}]
  fields:
    format: csv
    map: [{class: Field, label: "{name}", facts: {note: "{note}"}}]
"""


def _eng(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    files = {"objs": "name,note,store\nCampaign,a paid campaign,Postgres\nCampaign,lives in a group,Postgres\n"
                     "Budget,money to spend,\nLedger,the books,\nLedger,kept daily,\n",
             "comps": "name,note\nCampaign,an ad platform resource\nBudget,a budget screen\n",
             "parts": "name,parent\nLedger,Core\n",
             "fields": "name,note\nCampaign,campaign column\n"}
    for kind, body in files.items():
        (tmp_path / f"{kind}.csv").write_text(body)
        eng.ingest_file(tmp_path / f"{kind}.csv", kind)
    # everything but the table columns stands in for S1 output (the class was the model's choice)
    eng.conn.execute("UPDATE assertion SET origin='s1' WHERE subject NOT IN (SELECT id FROM entity WHERE class='Field')")
    return eng


def _classes(eng, label):
    return sorted(r["class"] for r in eng.conn.execute("SELECT class FROM entity WHERE label=?", (label,)).fetchall())


def test_plan_merges_the_minority_class_keeps_ties_blocked_and_fixed(tmp_path):
    eng = _eng(tmp_path)
    p = plan(eng)
    assert [(m["label"], m["from_class"], m["to_class"]) for m in p["merges"]] == [
        ("Campaign", "Component", "DomainObject")]
    why = {k["name"]: k["why"] for k in p["kept"]}
    assert why["budget"].startswith("tie")
    assert "partOf" in why["ledger"]
    assert _classes(eng, "Campaign") == ["Component", "DomainObject", "Field"]      # dry run writes nothing


def test_apply_moves_facts_keeps_the_column_and_audits(tmp_path):
    eng = _eng(tmp_path)
    r = run(eng, apply=True)
    assert r["merged"] == 1 and not r["refused"]
    assert _classes(eng, "Campaign") == ["DomainObject", "Field"]
    obj = eng.conn.execute("SELECT id FROM entity WHERE label='Campaign' AND class='DomainObject'").fetchone()["id"]
    notes = {x["object"] for x in eng.conn.execute(
        "SELECT object FROM assertion WHERE subject=? AND predicate='note' AND retracted_at IS NULL", (obj,)).fetchall()}
    assert notes == {"a paid campaign", "lives in a group", "an ad platform resource"}
    prop = eng.conn.execute("SELECT status, decided_by, payload FROM proposal WHERE kind='merge'").fetchone()
    assert prop["status"] == "accepted" and prop["decided_by"] == "consolidate" and "cross_class" in prop["payload"]
    assert run(eng, apply=True)["merged"] == 0                                        # idempotent
