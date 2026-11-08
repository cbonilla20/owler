"""Regression scenarios for the 2026-11-08 review fixes (docs/reviews/2026-11-08-code-review.md #2, #8, and the
CLI/mapper findings). Offline: recorded S1 answers, hashing embeddings, no categorizer."""

import json
from pathlib import Path

import pytest

from owler import cli
from owler.categorizer import NullCategorizer
from owler.config import Config
from owler.engine import Engine, load_mappers

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "examples" / "software-gold50"
ADR = DOMAIN / "data" / "adr" / "adr-0024-write-lock.md"     # multi-chunk ADR with several quarantines


def _engine(home: Path, **kw) -> Engine:
    cfg = Config(home=home, domain=DOMAIN)
    cfg.override(embed_provider="hash", embed_dim=256)
    cfg.save()
    eng = Engine(cfg, replay_only=True, decision=False, **kw)
    for line in (DOMAIN / "s1_cache.jsonl").read_text().splitlines():
        d = json.loads(line)
        eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
    return eng


def _counts(eng: Engine) -> tuple[int, int]:
    return (eng.conn.execute("SELECT count(*) FROM assertion").fetchone()[0],
            eng.conn.execute("SELECT count(*) FROM proposal").fetchone()[0])


def test_force_reingest_is_idempotent_for_assertions_and_proposals(tmp_path):
    eng = _engine(tmp_path / "h")
    try:
        eng.ingest_file(ADR, "adr")
        first = _counts(eng)
        assert first[1] > 0, "fixture should produce quarantine proposals"
        jsonl = len(eng.cfg.proposals_path.read_text().splitlines())
        assert eng.ingest_file(ADR, "adr")["status"] == "unchanged"
        eng.ingest_file(ADR, "adr", force=True)
        assert _counts(eng) == first
        assert len(eng.cfg.proposals_path.read_text().splitlines()) == jsonl
    finally:
        eng.close()


def test_interrupted_ingest_resumes_instead_of_reporting_unchanged(tmp_path):
    clean = _engine(tmp_path / "clean")
    try:
        clean.ingest_file(ADR, "adr")
        want = _counts(clean)
    finally:
        clean.close()

    eng = _engine(tmp_path / "crash")
    try:
        real, calls = eng.s1.extract, {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("model server went away")
            return real(*a, **k)

        eng.s1.extract = flaky
        with pytest.raises(RuntimeError):
            eng.ingest_file(ADR, "adr")
        eng.s1.extract = real
        assert _counts(eng) != want, "the crash should have left the source half-processed"
        assert eng.ingest_file(ADR, "adr")["status"] == "resumed"
        assert _counts(eng) == want
        assert eng.ingest_file(ADR, "adr")["status"] == "unchanged"
    finally:
        eng.close()


def test_no_decision_means_no_categorizer_even_in_replay(tmp_path):
    eng = _engine(tmp_path / "h")
    try:
        assert isinstance(eng.categorizer, NullCategorizer)
        r = eng.ingest_file(DOMAIN / "data" / "issues.json", "github_issues")   # used to fail: no cached answer
        assert r["accepted"] > 0 and r.get("triage_skipped", 0) > 0
    finally:
        eng.close()


def test_closing_keywords_ignore_negation():
    m = load_mappers(DOMAIN)
    assert m.closing_refs("Fixes #3, closes #5") == ["3", "5"]
    for text in ("This does not fix #31 completely", "won't close #4", "Never fixed #7", "Refs #2"):
        assert m.closing_refs(text) == [], text


def test_domain_saved_by_init_beats_owler_domain(tmp_path, monkeypatch):
    home = tmp_path / "h"
    Config(home=home, domain=ROOT / "examples" / "software").save()
    monkeypatch.setenv("OWLER_DOMAIN", str(DOMAIN))
    monkeypatch.setattr(cli.State, "home", home)
    monkeypatch.setattr(cli.State, "domain", None)
    assert cli.load_cfg().domain == ROOT / "examples" / "software"          # saved home wins over the env
    monkeypatch.setattr(cli.State, "domain", DOMAIN)
    assert cli.load_cfg().domain == DOMAIN                                  # explicit --domain wins over both
    monkeypatch.setattr(cli.State, "home", tmp_path / "fresh")
    monkeypatch.setattr(cli.State, "domain", None)
    assert cli.load_cfg().domain == DOMAIN                                  # no saved domain: env fallback
