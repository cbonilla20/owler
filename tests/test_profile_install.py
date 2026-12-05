"""Shipped profiles and reference domain (0.6.0): `owler profile list|install`, and `paths.bundled` from a wheel."""

import json
from pathlib import Path

from typer.testing import CliRunner

from owler import paths
from owler.cli import app
from owler.roles import load_models


def test_every_shipped_profile_loads():
    names = sorted(p.stem for p in paths.profiles_dir().glob("*.yaml"))
    assert {"claude-agent", "m4-omlx", "openai-compatible"} <= set(names)
    for n in names:
        assert load_models(paths.profiles_dir() / f"{n}.yaml") is not None


def test_profile_install_copies_and_refuses_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("OWLER_CONFIG_DIR", str(tmp_path))
    run = CliRunner().invoke
    listed = json.loads(run(app, ["--json", "profile", "list"]).stdout)
    assert "claude-agent" in listed["profiles"] and listed["install_to"] == str(tmp_path / "models.yaml")

    r = run(app, ["--json", "profile", "install", "claude-agent"])
    assert r.exit_code == 0, r.stdout
    assert (tmp_path / "models.yaml").read_text() == (paths.profiles_dir() / "claude-agent.yaml").read_text()
    assert run(app, ["--json", "profile", "install", "m4-omlx"]).exit_code == 1          # exists: needs --force
    assert run(app, ["--json", "profile", "install", "m4-omlx", "--force"]).exit_code == 0
    assert run(app, ["--json", "profile", "install", "nope"]).exit_code == 1


def test_installed_wheel_reads_the_bundled_copy(monkeypatch):
    monkeypatch.setattr(paths, "source_root", lambda: None)
    assert paths.profiles_dir() == Path(paths.__file__).resolve().parent / "bundled" / "profiles"
    # the wheel force-includes these two folders under owler/bundled/ (pyproject.toml)
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text()
    assert '"profiles" = "owler/bundled/profiles"' in text
    assert '"examples/software-gold50" = "owler/bundled/examples/software-gold50"' in text


def _prof(path: Path, dim: int) -> Path:
    path.write_text(f"version: 1\nengines:\n  h: {{kind: hash, dim: {dim}}}\nroles: {{embedder: h}}\n")
    return path


def test_an_ontology_can_carry_its_own_profile(tmp_path, monkeypatch):
    """Decision 110: OWLER_MODELS > the store's models.yaml > the user's. `-w NAME` alone picks the store's."""
    from owler.config import Config
    monkeypatch.delenv("OWLER_MODELS", raising=False)
    monkeypatch.setenv("OWLER_CONFIG_DIR", str(tmp_path / "user"))
    monkeypatch.setenv("OWLER_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "user").mkdir()
    _prof(tmp_path / "user" / "models.yaml", 64)
    home = tmp_path / "ws" / "onto"
    Config(home=home, domain=tmp_path).save()
    dim = lambda: Config.load(home).embed_dim
    assert dim() == 64                                                       # nothing of its own: the user's

    run = CliRunner().invoke
    r = run(app, ["--json", "-w", "onto", "profile", "install", str(_prof(tmp_path / "mine.yaml", 128)), "--store"])
    assert r.exit_code == 0, r.stdout
    assert json.loads(r.stdout)["to"] == str(home / "models.yaml") and dim() == 128
    assert json.loads(run(app, ["--json", "-w", "onto", "profile", "list"]).stdout)["active"] == str(home / "models.yaml")
    assert run(app, ["--json", "-w", "onto", "profile", "install", "claude-agent", "--store"]).exit_code == 1  # --force
    assert run(app, ["--json", "-w", "nope", "profile", "install", "claude-agent", "--store"]).exit_code == 1  # no store
    (tmp_path / "bad.yaml").write_text("version: 1\nengines: {}\nroles: {embedder: x}\n")
    assert run(app, ["--json", "-w", "onto", "profile", "install", str(tmp_path / "bad.yaml"),
                     "--store", "--force"]).exit_code == 1                       # validated before it is copied

    monkeypatch.setenv("OWLER_MODELS", str(_prof(tmp_path / "env.yaml", 32)))
    assert dim() == 32                                                       # the environment still wins
    monkeypatch.delenv("OWLER_MODELS")

    r = run(app, ["--json", "-w", "onto", "profile", "remove"])
    assert r.exit_code == 0 and not (home / "models.yaml").exists() and dim() == 64
    assert run(app, ["--json", "-w", "onto", "profile", "remove"]).exit_code == 1
