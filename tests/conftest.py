from pathlib import Path

import pytest

from owler.config import Config
from owler.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "examples" / "software"
DATA = DOMAIN / "data"


@pytest.fixture
def cfg(tmp_path):
    return Config(home=tmp_path / "home", domain=DOMAIN, embed_provider="hash", embed_dim=256)


@pytest.fixture
def eng(cfg):
    return Engine(cfg)


@pytest.fixture
def loaded(eng):
    eng.ingest_file(DATA / "issues.json", "github_issues")
    eng.ingest_file(DATA / "git_log.txt", "git_log")
    return eng
