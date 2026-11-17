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
