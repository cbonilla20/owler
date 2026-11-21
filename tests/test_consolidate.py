"""One name, one thing (decisions 103, 106): spelling variants, cross-class names and pending merge proposals."""

import json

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
    assert [(m["label"], m["from_class"], m["to_class"]) for m in p["cross_class"]] == [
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


# ---- decision 106 ------------------------------------------------------------------------------------------------

SCHEMA2 = """version: c2
extends: [core]
classes:
  Module: {parent: Component, description: a product module}
  Process: {description: something that happens}
predicates:
  note: {description: a note, domain: [Component, Process], range: string}
sources:
  comps:
    format: csv
    map: [{class: Component, label: "{name}", facts: {note: "{note}"}}]
  mods:
    format: csv
    map: [{class: Module, label: "{name}", facts: {note: "{note}"}}]
  procs:
    format: csv
    map: [{class: Process, label: "{name}", facts: {note: "{note}"}}]
"""


class StubCategorizer:
    """Answers P(same) from a table; counts the questions."""
    available = True

    def __init__(self, table):
        self.table, self.asked = table, []

    def decide(self, state, questions):
        name = next(n for n in self.table if f'"{n}"' in state)
        self.asked.append(name)
        return {"same": {"noul": self.table[name]}}


def _eng2(tmp_path, files, s1_only=()):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA2)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    for kind, body in files.items():
        (tmp_path / f"{kind}.csv").write_text(body)
        eng.ingest_file(tmp_path / f"{kind}.csv", kind)
    for label in s1_only:
        eng.conn.execute("UPDATE assertion SET origin='s1' WHERE subject IN (SELECT id FROM entity WHERE label=?)",
                         (label,))
    return eng


def _ids(eng, *labels):
    return [eng.conn.execute("SELECT id FROM entity WHERE label=?", (lb,)).fetchone()["id"] for lb in labels]


def test_spelling_variants_of_one_class_merge_into_the_best_supported(tmp_path):
    eng = _eng2(tmp_path, {"comps": "name,note\narq Worker,runs jobs\narq Worker,pulls from Redis\n"
                                    "arq Workers,two replicas\nContentBlock,a block\nContent Blocks,blocks of text\n"
                                    "scheduler.py,the scheduler file\nScheduler,runs jobs on time\n"})
    p = plan(eng)
    assert sorted((m["label"], m["into"]) for m in p["spelling"]) == [
        ("ContentBlock", "Content Blocks"), ("arq Workers", "arq Worker")]          # scheduler.py is code, Scheduler is not
    r = run(eng, apply=True)
    assert r["merged"] == 2 and _classes(eng, "arq Workers") == []
    aliases = {x["raw"] for x in eng.conn.execute("SELECT raw FROM alias").fetchall()}
    assert {"arq Workers", "ContentBlock"} <= aliases


def test_a_parser_class_is_refined_by_a_subclass_but_code_names_stay(tmp_path):
    # Billing and order_tracking come from a parser (deterministic); the Module entities from S1
    eng = _eng2(tmp_path, {"comps": "name,note\nBilling,a diagram node\norder_tracking,a folder\n",
                           "mods": "name,note\nBilling,charges customers\nOrder Tracking,tracks orders\n"},
                s1_only=())
    eng.conn.execute("UPDATE assertion SET origin='s1' WHERE subject IN (SELECT id FROM entity WHERE class='Module')")
    p = plan(eng)
    assert [(m["label"], m["from_class"], m["to_class"], m["rule"]) for m in p["cross_class"]] == [
        ("Billing", "Component", "Module", "refine")]
    assert any(k["name"] == "ordertracking" for k in p["kept"])                       # code: the folder is not the module
    run(eng, apply=True)
    assert _classes(eng, "Billing") == ["Module"]
    notes = {x["object"] for x in eng.conn.execute(
        "SELECT object FROM assertion a JOIN entity e ON e.id=a.subject WHERE e.label='Billing' "
        "AND a.retracted_at IS NULL").fetchall()}
    assert notes == {"a diagram node", "charges customers"}


def test_pending_proposals_are_decided_by_rules_then_the_categorizer_only_when_sure(tmp_path):
    eng = _eng2(tmp_path, {"procs": "name,note\nData Masking,hide names\nData Unmasking,restore names\n"
                                    "Final Output,the end\nOutput,what comes out\nMMR,diverse search\n"
                                    "MMR (Maximal Marginal Relevance),a reranker\nJob state,where a job is\n"
                                    "job status,status in Redis\nClause Rewriting,rewrite\nClause Ordering,order\n"
                                    "Validation,check\nVerification,verify\n"})
    pairs = [("Data Unmasking", "Data Masking"), ("Final Output", "Output"), ("MMR", "MMR (Maximal Marginal Relevance)"),
             ("Job state", "job status"), ("Clause Rewriting", "Clause Ordering"), ("Validation", "Verification")]
    for a, b in pairs:
        new, near = _ids(eng, a, b)
        eng.propose("merge", {"new": new, "near": near, "similarity": 0.88, "label": a}, None)
    p = plan(eng)
    assert {t["new"]["label"]: (t["verdict"], t["rule"]) for t in p["triage"]} == {
        "Data Unmasking": ("different", "negation"), "Final Output": ("different", "narrower"),
        "MMR": ("same", "alias"), "Job state": (None, None), "Clause Rewriting": (None, None),
        "Validation": (None, None)}

    eng.categorizer = StubCategorizer({"Job state": 0.97, "Clause Rewriting": 0.05, "Validation": 0.6})
    r = run(eng, apply=True)
    assert r["decided"] == {"accepted": 2, "rejected": 3, "asked": 3, "left_pending": 1}
    assert sorted(eng.categorizer.asked) == ["Clause Rewriting", "Job state", "Validation"]
    st = {json.loads(x["payload"])["label"]: x["status"] for x in eng.conn.execute(
        "SELECT payload, status FROM proposal WHERE kind='merge'").fetchall()}
    assert st == {"Data Unmasking": "rejected", "Final Output": "rejected", "MMR": "accepted",
                  "Job state": "accepted", "Clause Rewriting": "rejected", "Validation": "pending"}
    note = eng.conn.execute("SELECT decision_note FROM proposal WHERE payload LIKE '%Job state%'").fetchone()[0]
    assert "P(same)=0.97" in note


def test_without_a_categorizer_open_pairs_stay_pending(tmp_path):
    eng = _eng2(tmp_path, {"procs": "name,note\nJob state,where a job is\njob status,status in Redis\n"})
    new, near = _ids(eng, "Job state", "job status")
    eng.propose("merge", {"new": new, "near": near, "similarity": 0.88, "label": "Job state"}, None)
    r = run(eng, apply=True)
    assert r["decided"] == {"left_pending": 1} and "categorizer" in r


def test_ingest_consolidate_runs_the_step_after_the_write(tmp_path):
    from conftest import hermetic_cfg
    from typer.testing import CliRunner

    from owler.cli import app
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA2)
    home = tmp_path / "home"
    hermetic_cfg(home, dom)
    (tmp_path / "comps.csv").write_text("name,note\narq Worker,runs jobs\narq Workers,two replicas\n")
    r = CliRunner().invoke(app, ["--home", str(home), "--domain", str(dom), "--json", "ingest", str(tmp_path / "comps.csv"),
                                 "--kind", "comps", "--no-decision", "--consolidate"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["consolidate"]["merged"] == 1 and out["consolidate"]["spelling"] == 1
