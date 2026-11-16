"""Decision 78: headless harness calls. A fake CLI answers through the `command` adapter. Offline."""

import json
import sys

from owler.harness import load_harness, run_batches

FAKE = """import json, sys
items = json.loads(sys.stdin.read())
print("noise before " + json.dumps({it["key"]: {"facts": []} for it in items if "skip" not in it["key"]}))
"""


def test_command_harness_writes_valid_answers_and_logs(tmp_path):
    schema = {"type": "object", "properties": {"facts": {"type": "array"}}, "required": ["facts"]}
    for n, keys in ((1, ["a", "b"]), (2, ["c", "skip-me"])):
        (tmp_path / f"batch-00{n}.json").write_text(json.dumps({
            "model": "fake", "system": "extract", "output_schema": schema,
            "items": [{"key": k, "user": "Text:\nx"} for k in keys]}))
    (tmp_path / "fake.py").write_text(FAKE)
    h = load_harness("command", cmd=f"{sys.executable} {tmp_path / 'fake.py'} {{model}} {{system_file}}")

    res = run_batches(tmp_path, h, jobs=2, retries=1)

    assert res["answered"] == 1 and res["failed"] == ["batch-002.json"] and not res["cost_known"]
    assert json.loads((tmp_path / "answers-001.json").read_text()) == {"a": {"facts": []}, "b": {"facts": []}}
    assert not (tmp_path / "answers-002.json").exists()          # a missing key: never written half-answered
    log = [json.loads(line) for line in (tmp_path / "run-log.jsonl").read_text().splitlines()]
    assert len(log) == 3 and sum(r["ok"] for r in log) == 1    # batch 2 tried twice (one retry)
    assert run_batches(tmp_path, h)["to_answer"] == 1          # answered batches are skipped


def test_ingest_prepass_answers_through_the_profile_harness(tmp_path):
    import shutil
    from pathlib import Path

    from owler.config import Config
    from owler.engine import Engine
    from owler.harness import answer_missing

    gold = Path(__file__).parent.parent / "examples" / "software-gold50"
    (tmp_path / "fake.py").write_text(FAKE)
    (tmp_path / "models.yaml").write_text(
        "version: 1\nengines:\n"
        f"  agent: {{kind: agent, model: test-agent, harness: {{name: command, cmd: '{sys.executable} "
        f"{tmp_path / 'fake.py'}', batch: 2, jobs: 2}}}}\n"
        "  hash_embed: {kind: hash, dim: 64}\nroles: {s1_extractor: agent, embedder: hash_embed}\n")
    doc = tmp_path / "adr-0003-use-postgres.md"
    shutil.copy(gold / "data" / "adr" / doc.name, doc)
    cfg = Config(home=tmp_path / "store", domain=gold, models_file=str(tmp_path / "models.yaml"))
    cfg.apply_models()
    eng = Engine(cfg, decision=False)
    try:
        out = answer_missing(eng.cfg, eng.conn, [doc], "adr")
        run = out["runs"][0]
        assert out["prompts"] > 0 and run["loaded"] == run["prompts"] and not run["failed"]
        assert (Path(run["folder"]) / "run-log.jsonl").exists()
        eng.ingest_file(doc, "adr")                                    # replays: no AgentAnswerMissing
        assert eng.llm.hits == run["prompts"]
        assert answer_missing(eng.cfg, eng.conn, [doc], "adr")["prompts"] == 0   # nothing left to ask
    finally:
        eng.close()
