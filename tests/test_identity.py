"""Decision 109: the agent stage of `consolidate` groups names no rule can join. A fake CLI plays the agent. Offline."""

import json
import re
import sys

from owler.config import Config
from owler.consolidate import run
from owler.engine import Engine
from owler.identity import blocks

SCHEMA = """version: i1
extends: [core]
classes:
  Person: {description: a person, merge: {agent: true}}
  Repository: {description: a git repository}
  Commit: {description: a commit, key_pattern: '[0-9a-f]+', key_case: lower}
predicates:
  authoredBy: {description: who made it, domain: Commit, range: Person}
  inRepository: {description: where it is, domain: Commit, range: Repository}
sources:
  commits:
    format: csv
    map: [{class: Commit, key: "{sha}", facts: {authoredBy: {class: Person, label: "{author}"},
                                                inRepository: {class: Repository, label: "{repo}"}}}]
"""

# Plays the agent: reads the names from the prompt, answers fixed groups, counts its calls.
FAKE = r"""import json, re, sys, pathlib
items = json.loads(sys.stdin.read())
text = items[0]["user"]
ids = {name: i for i, name in re.findall(r'^\[(e\d+)\] "(.*)"$', text, re.M)}
calls = pathlib.Path(sys.argv[1])
calls.write_text(str(int(calls.read_text() or 0) + 1) if calls.exists() else "1")
groups = [
    {"ids": [ids["Lucia Vega"], ids["lucia-vega-acme"]], "confidence": "high", "reason": "same commits repo"},
    {"ids": [ids["Ana"], ids["Ana Ruiz"]], "confidence": "medium", "reason": "first name only"},
    {"ids": [ids["Bob Stone"], "e999"], "confidence": "high", "reason": "unknown id"},
]
print(json.dumps({"groups": {"groups": groups}}))
"""

ROWS = ("sha,author,repo\n"
        "a1,Lucia Vega,core\na2,Lucia Vega,core\na3,lucia-vega-acme,core\n"
        "b1,Ana,ui\nb2,Ana Ruiz,ui\nc1,Bob Stone,infra\nd1,Carla Diaz,infra\n")


def _eng(tmp_path, with_agent=True):
    dom = tmp_path / "dom"
    dom.mkdir(exist_ok=True)
    (dom / "schema.yaml").write_text(SCHEMA)
    (tmp_path / "fake.py").write_text(FAKE)
    agent = (f"  agent: {{kind: agent, model: test-agent, harness: {{name: command, cmd: '{sys.executable} "
             f"{tmp_path / 'fake.py'} {tmp_path / 'calls.txt'}'}}}}\n") if with_agent else ""
    (tmp_path / "models.yaml").write_text(
        "version: 1\nengines:\n" + agent + "  hash_embed: {kind: hash, dim: 64}\n"
        "roles: {" + ("s1_extractor: agent, " if with_agent else "") + "embedder: hash_embed}\n")
    cfg = Config(home=tmp_path / "store", domain=dom, models_file=str(tmp_path / "models.yaml"))
    cfg.apply_models()
    eng = Engine(cfg, decision=False)
    (tmp_path / "commits.csv").write_text(ROWS)
    eng.ingest_file(tmp_path / "commits.csv", "commits")
    return eng


def _people(eng):
    return sorted(r["label"] for r in eng.conn.execute("SELECT label FROM entity WHERE class='Person'").fetchall())


def test_high_groups_merge_medium_wait_bad_groups_drop_and_answers_replay(tmp_path):
    eng = _eng(tmp_path)
    try:
        plan = run(eng, apply=False)
        assert plan["agent"]["names"] == {"Person": 6} and plan["agent"]["would_ask"] == {"Person": 1}
        assert not (tmp_path / "calls.txt").exists()                     # a plan never asks

        r = run(eng, apply=True)["agent"]
        assert r["calls"] == {"asked": 1} and r["merged"] == 1 and r["pending"] == 1 and r["dropped"] == 1
        people = _people(eng)
        assert "lucia-vega-acme" not in people and "Lucia Vega" in people     # into the full name
        assert {"Ana", "Ana Ruiz", "Bob Stone", "Carla Diaz"} <= set(people)
        alias = eng.conn.execute("SELECT raw FROM alias a JOIN entity e ON e.id=a.entity_id "
                                 "WHERE e.label='Lucia Vega'").fetchall()
        assert "lucia-vega-acme" in {a["raw"] for a in alias}                     # the handle is kept as a name
        notes = [json.loads(p["payload"]) for p in eng.conn.execute(
            "SELECT payload FROM proposal WHERE kind='merge' AND status='pending'").fetchall()]
        assert [n["confidence"] for n in notes if n.get("rule") == "agent"] == ["medium"]

        prof = eng.conn.execute("SELECT response FROM llm_cache WHERE key LIKE 'id:%'").fetchall()
        assert len(prof) == 1                                                         # cached
        log = (tmp_path / "store" / "agent-runs" / "consolidate-run-log.jsonl").read_text().splitlines()
        assert json.loads(log[0])["ok"] and json.loads(log[0])["names"] == 6
    finally:
        eng.close()


def test_profile_shows_what_a_name_reaches_through_its_commits(tmp_path):
    from owler.identity import profile
    eng = _eng(tmp_path)
    try:
        e = eng.conn.execute("SELECT id FROM entity WHERE label='Lucia Vega'").fetchone()["id"]
        lines = profile(eng, e, "Lucia Vega")
        assert any(re.match(r"2 Commit -> authoredBy it; through them: inRepository core \(2\)", x) for x in lines)
    finally:
        eng.close()


def test_without_an_agent_engine_the_stage_is_skipped(tmp_path):
    eng = _eng(tmp_path, with_agent=False)
    try:
        r = run(eng, apply=True)
        assert "skipped" in r["agent"] and len(_people(eng)) == 6
        assert run(eng, apply=True, agent=False).get("agent") is None
    finally:
        eng.close()


def test_big_classes_are_cut_into_blocks_of_related_names():
    ents = [{"label": n, "n": 1} for n in ("Pablo Ortega", "portega", "Bob Stone", "bstone", "Stone Age",
                                           "Zed", "Ann Lee")]
    got = [sorted(e["label"] for e in b) for b in blocks(ents, size=3)]
    assert ["Pablo Ortega", "portega"] in got                  # a token inside a handle links them
    assert any({"Bob Stone", "Stone Age"} <= set(b) for b in got)     # a shared token
    assert all(len(b) <= 3 for b in got) and not any("Zed" in b for b in got)   # unlinked names are never asked


def test_the_group_merges_into_the_most_complete_full_name():
    from owler.identity import _target
    g = [{"label": "Tomas H", "n": 190}, {"label": "Tomas Herrera", "n": 5}, {"label": "tomasherrera-acme", "n": 9}]
    assert _target(g)["label"] == "Tomas Herrera"
    assert _target([{"label": "nico", "n": 1}, {"label": "nicoarias", "n": 111}])["label"] == "nicoarias"
