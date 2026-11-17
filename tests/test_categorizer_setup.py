"""`owler categorizer setup` (decisions 82, 104): only acts when nothing usable is set; never runs model code untrusted.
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


def test_mlx_backend_refuses_off_apple_silicon(cfgdir, monkeypatch):
    monkeypatch.setattr(cs, "apple_silicon", lambda: False)
    with pytest.raises(RuntimeError, match="--backend torch"):
        cs.setup(backend="mlx")


def test_auto_picks_torch_off_apple_silicon_and_needs_trust(cfgdir, tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "apple_silicon", lambda: False)
    started = []
    monkeypatch.setattr(cs, "start", lambda *a, **k: started.append((a, k)))
    folder = tmp_path / "orig"
    folder.mkdir()
    (folder / "modeling_decision2.py").write_text("x = 1\n")
    with pytest.raises(PermissionError, match=r"torch server executes Python.*modeling_decision2\.py"):
        cs.setup(model_dir=folder)
    assert not started
    assert cs.detect()["backend"] == "torch"


def test_torch_runner_is_isolated_and_uses_the_index(monkeypatch, tmp_path):
    monkeypatch.setattr(cs.shutil, "which", lambda name: f"/bin/{name}")
    argv = cs.runner_command(tmp_path, 8011, cs.TORCH, "cuda", "https://example.org/whl/cu128")
    assert argv[argv.index("--index") + 1] == "https://example.org/whl/cu128"
    assert "torch" in argv and "transformers>=5.17" in argv and "mlx>=0.32.3" not in argv
    i = argv.index("python")
    assert argv[i + 1] == "-I" and argv[i + 2].endswith("categorizer_server.py")
    assert argv[argv.index("--device") + 1] == "cuda" and argv[argv.index("--name") + 1] == "Decision-2.0-Sol-2B"


def test_url_binds_an_existing_server_with_the_right_thresholds(cfgdir, monkeypatch):
    monkeypatch.setattr(cs, "health", lambda url, timeout=3.0, key=None: {"status": "ok", "model": "Decision-2.0-Sol-2B",
                                                                         "device": "cuda"})
    out = cs.setup(url="http://gpu-box:8000/v1", api_key_env="OWLER_CAT_KEY")
    assert out["action"] == "bound" and out["backend"] == "remote"
    eng = yaml.safe_load((cfgdir / "models.yaml").read_text())["engines"][cs.ENGINE]
    assert eng["base_url"] == "http://gpu-box:8000/v1" and eng["api_key_env"] == "OWLER_CAT_KEY"
    assert eng["thresholds"] == cs.TORCH.thresholds


def test_url_refuses_a_server_that_does_not_answer(cfgdir, monkeypatch):
    monkeypatch.setattr(cs, "health", lambda url, timeout=3.0, key=None: None)
    with pytest.raises(RuntimeError, match="no System One server"):
        cs.setup(url="http://nowhere:8000/v1")


def test_server_api_with_a_fake_model():
    import json
    import threading
    from http.server import HTTPServer

    from owler import categorizer_server as srv

    class Fake:
        def system_one(self, state, questions):
            return {"answers": {k: {"yes": 0.9, "no": 0.1} for k in questions}}

    httpd = HTTPServer(("127.0.0.1", 0), srv.make_handler(Fake(), "Decision-2.0-Sol-2B", "cpu"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_port}/v1"
        assert cs.health(base)["device"] == "cpu"
        from owler.categorizer import HTTPSystemOneCategorizer
        ans = HTTPSystemOneCategorizer(base, "Decision-2.0-Sol-2B").decide("s", {"q": {"type": "yes_no"}})
        assert ans == {"q": {"yes": 0.9, "no": 0.1}}
        import httpx
        r = httpx.post(f"{base}/systemone", json={"model": "other", "state": "s", "questions": {}})
        assert r.status_code == 400 and json.loads(r.text)["model"] == "Decision-2.0-Sol-2B"
    finally:
        httpd.shutdown()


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
    monkeypatch.setattr(cs, "health", lambda url, timeout=3.0, key=None: {"status": "ok", "model": "M"})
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
