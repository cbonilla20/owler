"""Evidence from code at a pinned commit (decision 89): `format: code`, line locations, verify, drift. Offline."""

import subprocess

from owler import drift, query
from owler.config import Config
from owler.engine import Engine

SCHEMA = """version: c1
extends: [core]
classes: {}
predicates: {}
sources:
  code:
    format: code
    mapper: imports
"""
MAPPERS = '''
import re
from owler.models import Candidate, Ref

def imports(rec):
    mod = rec.source_uri.rsplit(":", 1)[-1].removesuffix(".py").replace("/", ".")
    return [Candidate(Ref("Component", label=mod), "dependsOn", Ref("Component", label=m.group(1)),
                      quote=m.group(0), origin="s0")
            for m in re.finditer(r"^import (\\w+)$", rec.text, flags=re.M)]
'''


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, text=True).stdout.strip()


def test_code_facts_cite_lines_at_a_commit_and_drift_against_head(tmp_path):
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "pkg" / "app.py").write_text('"""App."""\n\nimport storage\n\n\ndef main():\n    pass\n\nimport cache\n')
    (repo / "README.md").write_text("not code\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "one")
    sha = _git(repo, "rev-parse", "HEAD")
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    (dom / "mappers.py").write_text(MAPPERS)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    res = eng.ingest_code(repo, "code", ["**/*.py"])
    assert [r["file"] for r in res] == ["pkg/app.py"] and res[0]["accepted"] == 2
    view = query.entity_view(eng, "pkg.app", "Component")
    locs = sorted(e["location"] for f in view["outgoing"] for e in f["evidence"])
    assert locs == [f"pkg/app.py:3 @ {sha[:12]}", f"pkg/app.py:9 @ {sha[:12]}"]
    assert query.verify(eng)["provenance_completeness"] == 1.0
    assert drift.check(eng)["results"][0]["status"] == "unchanged"
    (repo / "pkg" / "app.py").write_text('"""App."""\n\nimport storage\n')      # `import cache` removed on main
    _git(repo, "commit", "-qam", "two")
    r = drift.check(eng)["results"][0]
    assert r["status"] == "changed" and [f["object"] for f in r["facts_gone_list"]] == ["cache"]
    assert eng.ingest_code(repo, "code", ["pkg/*.py"], commit=sha)[0]["status"] == "unchanged"   # pinned
    eng.close()
