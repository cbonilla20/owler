"""The MLX categorizer server's policies, with a fake engine (no mlx needed)."""

import json
import threading
from pathlib import Path

import httpx
import pytest

from owler import categorizer_server_mlx as srv
from owler import categorizer_setup as cs


class Fake:
    name = "Decision-2.0-Sol-2B-MLX-4bit"

    def system_one(self, state, questions):
        return {q: {"type": "noul", "noul": 0.9} for q in questions}, len(state)


@pytest.fixture
def cfgdir(tmp_path, monkeypatch):
    monkeypatch.setenv("OWLER_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.delenv("OWLER_MODELS", raising=False)
    monkeypatch.setattr("owler.paths.models_candidates", lambda: [tmp_path / "cfg" / "models.yaml"])
    return tmp_path / "cfg"


@pytest.fixture
def mem(monkeypatch):
    m = {"active_gb": 1.0, "cache_gb": 0.0, "peak_gb": 2.0}
    cleared = []
    monkeypatch.setattr(srv, "memory", lambda: dict(m))
    monkeypatch.setattr(srv, "release", lambda: cleared.append(1))
    return m, cleared


def serve(policy: dict):
    base = {"cache_limit_gb": 0.5, "max_memory_gb": 8.0, "idle_timeout_s": 0, "max_questions": 4, "max_body_mb": 1.0,
            "batch_tokens": 16384}
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler, Fake(), Fake.name, {**base, **policy})
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("code", httpd.run()), daemon=True)
    t.start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}", t, box


def test_answers_clears_the_cache_and_reports_memory(mem):
    _, cleared = mem
    httpd, url, t, _ = serve({})
    try:
        r = httpx.post(f"{url}/v1/systemone", json={"model": Fake.name, "state": "abc",
                                                     "questions": {"q": {"type": "noul", "instructions": "x"}}})
        assert r.status_code == 200 and r.json()["answers"]["q"]["noul"] == 0.9
        assert r.json()["usage"]["input_tokens"] == 3 and cleared
        h = httpx.get(f"{url}/health").json()
        assert h["requests"] == 1 and h["memory"]["active_gb"] == 1.0 and h["policy"]["max_questions"] == 4
    finally:
        httpd.exit_code = 0
        t.join(3)


def test_limits_and_model_check(mem):
    httpd, url, t, _ = serve({})
    try:
        many = {f"q{i}": {"type": "noul", "instructions": "x"} for i in range(5)}
        assert httpx.post(f"{url}/systemone", json={"state": "s", "questions": many}).status_code == 413
        big = {"state": "x" * (2 * 1024 * 1024), "questions": {}}
        assert httpx.post(f"{url}/systemone", content=json.dumps(big)).status_code == 413
        r = httpx.post(f"{url}/systemone", json={"model": "other", "state": "s", "questions": {}})
        assert r.status_code == 400 and r.json()["model"] == Fake.name
        assert httpx.post(f"{url}/systemone", json={"state": "s"}).status_code == 422
    finally:
        httpd.exit_code = 0
        t.join(3)


def test_exits_when_idle(mem):
    _, _, t, box = serve({"idle_timeout_s": 1})
    t.join(5)
    assert not t.is_alive() and box["code"] == 0


def test_exits_over_the_memory_budget(mem):
    m, _ = mem
    _, url, t, box = serve({"max_memory_gb": 4.0})
    m["active_gb"] = 5.0                                  # still over the budget after the cache is cleared
    httpx.post(f"{url}/systemone", json={"state": "s", "questions": {"q": {"type": "noul", "instructions": "x"}}})
    t.join(5)
    assert not t.is_alive() and box["code"] == srv.EXIT_OVER_BUDGET


def test_setup_runs_owlers_server_never_the_folders(monkeypatch):
    monkeypatch.setattr(cs.shutil, "which", lambda name: f"/bin/{name}")
    argv = cs.runner_command(Path("/models/mlx"), 8000, cs.MLX, idle_timeout=600, max_memory_gb=6)
    assert argv[argv.index("python") + 1] == "-I"
    assert argv[argv.index("-I") + 1].endswith("categorizer_server_mlx.py")
    assert not any(a.endswith("mlx_decision.py") for a in argv) and "uvicorn" not in argv
    assert argv[argv.index("--idle-timeout") + 1] == "600" and argv[argv.index("--max-memory-gb") + 1] == "6"


def test_status_drops_a_stale_pid_file(cfgdir, monkeypatch):
    cfgdir.mkdir()
    pid_file, _ = cs.state_files()
    pid_file.write_text("999999")
    monkeypatch.setattr(cs, "alive", lambda pid: False)
    out = cs.status()
    assert "started_by_owler" not in out and not pid_file.exists()


def test_clean_question_matches_the_runner():
    q = srv.clean_question({"type": "noul", "instructions": {"a": 1}, "criteria": {"true": "yes", "false": ""}})
    assert q["instructions"] == '{"a": 1}' and "criteria" not in q
    assert srv.clean_question({"type": "choice", "instructions": "x", "criteria": {"a": ""}})["criteria"] == {"a": "a"}
