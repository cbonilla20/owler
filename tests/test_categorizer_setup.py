"""`owler categorizer setup` (decision 82): only acts when nothing usable is set; never runs model code untrusted.
No process is started here."""

import pytest
import yaml

from owler import categorizer_setup as cs
from owler.roles import load_models


@pytest.fixture
def cfgdir(tmp_path, monkeypatch):
    monkeypatch.setenv("OWLER_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.delenv("OWLER_MODELS", raising=False)
    monkeypatch.setattr("owler.paths.models_candidates",                  # no checkout models.yaml fallback
                        lambda: [tmp_path / "cfg" / "models.yaml"])
    return tmp_path / "cfg"


def test_no_profile_means_not_configured(cfgdir):
    assert cs.status()["state"] == "not configured"


def test_setup_refuses_off_apple_silicon(cfgdir, monkeypatch):
    monkeypatch.setattr(cs, "apple_silicon", lambda: False)
    with pytest.raises(RuntimeError, match="transformers_classifier"):
        cs.setup()


def test_setup_needs_trust_before_running_the_folder_code(cfgdir, tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "apple_silicon", lambda: True)
    started = []
    monkeypatch.setattr(cs, "start", lambda *a, **k: started.append(a))
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "mlx_decision.py").write_text("print('hi')\n")
    with pytest.raises(PermissionError, match=r"mlx_decision\.py"):
        cs.setup(model_dir=folder)
    assert not started
    with pytest.raises(FileNotFoundError):
        cs.setup(model_dir=tmp_path / "missing")


def test_setup_is_a_no_op_when_the_categorizer_answers(cfgdir, monkeypatch):
    cfgdir.mkdir()
    (cfgdir / "models.yaml").write_text(
        "version: 1\nengines:\n  c: {kind: http_systemone, base_url: 'http://localhost:8123/v1', model: M}\n"
        "roles: {categorizer: c}\n")
    monkeypatch.setattr(cs, "health", lambda url, timeout=3.0: {"status": "ok", "model": "M"})
    out = cs.setup()
    assert out["action"] == "none" and out["state"] == "running"


def test_bind_keeps_a_backup_and_the_profile_valid(cfgdir):
    cfgdir.mkdir()
    prof = cfgdir / "models.yaml"
    prof.write_text("version: 1\nengines:\n  h: {kind: hash, dim: 8}\n  n: {kind: none}\n"
                    "roles: {embedder: h, categorizer: n}\n")
    out = cs.bind("http://127.0.0.1:8000/v1", "Decision-2.0-Sol-2B-MLX-4bit")
    assert out["backup"] and "categorizer: n" in (cfgdir / "models.yaml.bak").read_text()
    m = load_models(prof)
    assert m.roles["categorizer"] == cs.ENGINE and m.roles["embedder"] == "h"
    assert m.engine("categorizer").thresholds.support_min == 0.5


def test_bind_without_a_profile_starts_from_claude_agent(cfgdir):
    out = cs.bind("http://127.0.0.1:8000/v1", "M")
    raw = yaml.safe_load((cfgdir / "models.yaml").read_text())
    assert out["backup"] is None and raw["roles"]["s1_extractor"] == "haiku_agent"
    assert raw["roles"]["categorizer"] == cs.ENGINE
