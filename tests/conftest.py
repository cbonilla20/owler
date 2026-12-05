"""Shared test setup.

Tests replay recorded model answers, so they load the profile those answers were recorded with
(examples/software-gold50/recorded-with.yaml), never the models profile of the machine they run on.

The golden store (every file of examples/software-gold50 ingested with recorded answers) is built once per run.
`golden_store` is shared and must not be written to; a test that writes takes `golden_copy`, its own copy.
Test budget (review 2026-11-13, T4): parsers and filters are tested as functions; end-to-end assertions go on the
golden store, not on a new store per feature.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

from owler import reference
from owler.config import Config
from owler.engine import Engine

# A git hook (scripts/hooks/pre-commit runs this suite) exports GIT_DIR, GIT_INDEX_FILE and friends, and `git -C`
# does not override them: the scratch repositories tests create would write into Owler's own index and branch.
for _k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_PREFIX"):
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "examples" / "software-gold50"
RECORDED = DOMAIN / "recorded-with.yaml"


@pytest.fixture(autouse=True)
def _recorded_models_profile(monkeypatch):
    monkeypatch.setenv("OWLER_MODELS", str(RECORDED))


def hermetic_cfg(home: Path, domain: Path = DOMAIN) -> Config:
    """A saved config for a test store: hash embeddings (no server), models from the recorded profile."""
    cfg = Config(home=home, domain=domain)
    cfg.overrides = {"embed_provider": "hash", "embed_dim": 256}
    cfg.apply_models()
    cfg.save()
    return cfg


@pytest.fixture(scope="session")
def golden_store(tmp_path_factory) -> Path:
    """Built once per run. Read-only by convention: use `golden_copy` to write."""
    home = tmp_path_factory.mktemp("golden") / "store"
    with pytest.MonkeyPatch.context() as mp:        # session fixtures run before the function-scoped autouse one
        mp.setenv("OWLER_MODELS", str(RECORDED))
        eng = Engine(hermetic_cfg(home), replay_only=True)
        for line in (DOMAIN / "s1_cache.jsonl").read_text().splitlines():
            d = json.loads(line)
            eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
        reference.ingest(eng, DOMAIN)                # files, then the team database (decisions 80, 81)
        eng.close()
    return home


@pytest.fixture
def golden_copy(golden_store, tmp_path) -> Path:
    """A private, writable copy of the golden store."""
    copy = tmp_path / "golden-copy"
    shutil.copytree(golden_store, copy)
    return copy
