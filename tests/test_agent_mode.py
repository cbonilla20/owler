"""Decision 74: engine kind `agent`. Prompts out, answers in, ingest replays with no model call. Offline."""

import json
import shutil
from pathlib import Path

import pytest

from owler.agent import collect_prompts, import_answers, write_batches
from owler.config import Config
from owler.engine import Engine
from owler.llm import AgentAnswerMissing

GOLD = Path(__file__).parent.parent / "examples" / "software-gold50"
PROFILE = """version: 1
engines:
  agent: {kind: agent, model: test-agent}
  hash_embed: {kind: hash, dim: 64}
roles: {s1_extractor: agent, embedder: hash_embed}
"""


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "models.yaml").write_text(PROFILE)
    docs = tmp_path / "adr"
    docs.mkdir()
    for name in ("adr-0003-use-postgres.md", "adr-0007-use-sqlite.md"):
        shutil.copy(GOLD / "data" / "adr" / name, docs / name)
    cfg = Config(home=tmp_path / "store", domain=GOLD, models_file=str(tmp_path / "models.yaml"))
    cfg.apply_models()
    return cfg, sorted(docs.glob("*.md")), tmp_path


def test_prompts_answers_then_ingest_replays(setup):
    cfg, files, tmp = setup
    assert cfg.llm_kind == "agent" and cfg.llm_base_url is None

    prompts = collect_prompts(cfg, files, "adr")
    assert prompts and all(p["model"] == "test-agent" for p in prompts)
    assert not cfg.db_path.exists()                      # the dry run never touches the real store

    eng = Engine(cfg, decision=False)
    with pytest.raises(AgentAnswerMissing, match="owler agent prompts"):
        eng.ingest_file(files[0], "adr")
    eng.close()

    out = tmp / "batches"
    info = write_batches(prompts, out, size=1)
    assert info["batches"] == len(prompts) and (out / "TASK.md").exists()
    for i, bf in enumerate(sorted(out.glob("batch-*.json"))):
        batch = json.loads(bf.read_text())
        item = batch["items"][0]
        text = item["user"].split("\nText:\n", 1)[1]
        quote = next(line for line in text.splitlines() if len(line.split()) > 3)
        facts = [] if i else [{"subject_class": "Decision", "subject": "ADR-3", "predicate": "affects",
                               "object_class": "Component", "object": "Storage layer", "modality": "factual",
                               "quote": quote}]
        (out / bf.name.replace("batch-", "answers-")).write_text(json.dumps({item["key"]: {"facts": facts}}))

    eng = Engine(cfg, decision=False)
    st = import_answers(eng.conn, out)
    assert st["answered"] == len(prompts) and st["missing"] == st["invalid"] == 0 and st["facts"] == 1
    for f in files:
        eng.ingest_file(f, "adr")
    assert eng.llm.calls == 0 and eng.llm.hits == len(prompts)
    eng.close()
    assert collect_prompts(cfg, files, "adr") == []        # everything answered: nothing left to ask


def test_invalid_and_missing_answers_are_reported(setup):
    cfg, files, tmp = setup
    out = tmp / "batches"
    write_batches(collect_prompts(cfg, files[:1], "adr"), out, size=100)
    batch = json.loads((out / "batch-001.json").read_text())
    keys = [it["key"] for it in batch["items"]]
    (out / "answers-001.json").write_text(json.dumps({keys[0]: {"facts": [{"subject": "x"}]}}))   # schema-invalid
    eng = Engine(cfg, decision=False)
    st = import_answers(eng.conn, out)
    eng.close()
    total = sum(len(json.loads(b.read_text())["items"]) for b in out.glob("batch-*.json"))   # one batch per pass
    assert st["invalid"] == 1 and st["missing"] == total - 1 and st["answered"] == 0


def test_task_explains_discovery_mode_only_for_discovery_prompts(tmp_path):
    base = {"key": "k", "model": "m", "user": "card\nText:\nx", "schema": {"type": "object"}}
    write_batches([{**base, "system": "Extract. Discovery mode: use other."}], tmp_path / "d")
    write_batches([{**base, "system": "Extract."}], tmp_path / "n")
    assert "DISCOVERY MODE" in (tmp_path / "d" / "TASK.md").read_text()
    assert "DISCOVERY MODE" not in (tmp_path / "n" / "TASK.md").read_text()
    assert "{discover_note}" not in (tmp_path / "n" / "TASK.md").read_text()
