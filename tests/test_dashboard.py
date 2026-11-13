"""Roadmap step 13 / decision 62: the dashboard reads a store and writes one HTML file, nothing else."""

import hashlib
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from owler import query
from owler.cli import app
from owler.config import Config
from owler.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "examples" / "software-gold50"


@pytest.fixture(scope="module")
def home(tmp_path_factory) -> Path:
    home = tmp_path_factory.mktemp("dash") / "store"
    cfg = Config(home=home, domain=DOMAIN)
    cfg.overrides = {"embed_provider": "hash", "embed_dim": 256}
    cfg.apply_models()
    cfg.save()
    eng = Engine(cfg, replay_only=True)
    for line in (DOMAIN / "s1_cache.jsonl").read_text().splitlines():
        d = json.loads(line)
        eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
    data = DOMAIN / "data"
    eng.ingest_file(data / "issues.json", "github_issues")
    eng.ingest_file(data / "git_log.txt", "git_log")
    for f in sorted((data / "adr").glob("*.md")):
        eng.ingest_file(f, "adr")
    eng.close()
    return home


def _digest(home: Path) -> dict[str, str]:
    return {str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(home.rglob("*")) if p.is_file()}


def test_dashboard_is_read_only_and_every_fact_links_to_a_verified_quote(home, tmp_path):
    before = _digest(home)
    out = tmp_path / "dash.html"
    r = CliRunner().invoke(app, ["--home", str(home), "--domain", str(DOMAIN), "--json", "dashboard", "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert _digest(home) == before                       # no byte changed, no graph-check.json written
    assert not (home / query.GRAPH_CHECK_FILE).exists()

    html = out.read_text()
    assert "http://" not in html.split('<script id="data"')[0] and "https://" not in html.split('<script id="data"')[0]
    blob = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.DOTALL).group(1)
    d = json.loads(blob.replace("<\\/", "</"))

    ents = {e["id"] for e in d["entities"]}
    eng = Engine(Config.load(home, DOMAIN), read_only=True, decision=False)
    live = eng.conn.execute("SELECT count(*) FROM assertion WHERE status='accepted' AND retracted_at IS NULL").fetchone()[0]
    eng.close()
    assert len(d["facts"]) == live
    for f in d["facts"]:                                  # every node and edge carries its quote, re-verified
        assert f["s"] in ents and (not f["ent"] or f["o"] in ents)
        assert f["ev"] and all(e["ok"] and e["q"] for e in f["ev"])
    assert d["provenance"]["completeness"] == 1.0
    assert d["graph_check"]["conforms"] is not None and d["cqs"]["total"] == 25
    assert d["contradictions"]["by_kind"].get("superseded_source")
    assert {i["level"] for i in d["insights"]} <= {"good", "warn", "bad", "info"}
    assert sum(p["n"] for p in d["pairs"]) == sum(1 for f in d["facts"] if f["ent"])


def test_dashboard_flags_a_quote_that_no_longer_verifies(home, tmp_path):
    import shutil

    from owler import dashboard

    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    eng = Engine(Config.load(copy, DOMAIN), decision=False)
    aid = eng.conn.execute("SELECT assertion_id FROM evidence LIMIT 1").fetchone()[0]
    eng.conn.execute("UPDATE evidence SET quote='tampered quote' WHERE assertion_id=?", (aid,))
    d = dashboard.build(eng, checks=False)
    eng.close()
    assert d["provenance"]["completeness"] < 1.0
    bad = [i for i in d["insights"] if i["level"] == "bad"]
    assert bad and "no longer verifies" in bad[0]["title"]


def _cli(home: Path, *args: str):
    return CliRunner().invoke(app, ["--home", str(home), "--domain", str(DOMAIN), "--json", *args])


def test_if_needed_skips_an_unchanged_store_and_rebuilds_after_a_change(home, tmp_path):
    import shutil

    from owler import dashboard

    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    out = tmp_path / "dash.html"
    first = json.loads(_cli(copy, "dashboard", "--no-checks", "--out", str(out)).output)
    assert first["skipped"] is False and dashboard.page_fingerprint(out) == first["fingerprint"]
    before = _digest(copy)
    again = json.loads(_cli(copy, "dashboard", "--no-checks", "--if-needed", "--out", str(out)).output)
    assert again["skipped"] is True and _digest(copy) == before
    other_mode = json.loads(_cli(copy, "dashboard", "--if-needed", "--out", str(out)).output)
    assert other_mode["skipped"] is False                    # a page without checks is not the page with them

    # post-write hook: a review decision refreshes the page; a refused one leaves it alone
    fp = dashboard.page_fingerprint(out)
    bad = _cli(copy, "review", "relabel", "Decision:NO-SUCH", "x", "--dashboard", str(out))
    assert bad.exit_code != 0 and dashboard.page_fingerprint(out) == fp
    r = _cli(copy, "review", "relabel", "Decision:ADR-7", "Storage choice", "--note", "t", "--dashboard", str(out))
    assert r.exit_code == 0, r.output
    assert dashboard.page_fingerprint(out) not in (None, fp)
    assert "Storage choice" in out.read_text()
    assert not list(copy.glob("*.html")) and not (copy / query.GRAPH_CHECK_FILE).exists()
