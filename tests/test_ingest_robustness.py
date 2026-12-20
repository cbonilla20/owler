"""Regression scenarios for the 2026-11-08 review fixes (findings #2 and #8 of the 2026-11-08 code review,
and the CLI/mapper findings). Offline: recorded S1 answers, hashing embeddings, no categorizer."""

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
    few = tmp_path / "issues.json"                                          # a few issues show it; all 54 add time only
    few.write_text(json.dumps(json.loads((DOMAIN / "data" / "issues.json").read_text())[:5]))
    try:
        assert isinstance(eng.categorizer, NullCategorizer)
        r = eng.ingest_file(few, "github_issues")   # used to fail: no cached answer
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
    saved = tmp_path / "saved-domain"                                       # any domain other than the env's
    saved.mkdir()
    (saved / "schema.yaml").write_text((DOMAIN / "schema.yaml").read_text())
    Config(home=home, domain=saved).save()
    monkeypatch.setenv("OWLER_DOMAIN", str(DOMAIN))
    monkeypatch.setattr(cli.State, "home", home)
    monkeypatch.setattr(cli.State, "domain", None)
    assert cli.load_cfg().domain == saved                                   # saved home wins over the env
    monkeypatch.setattr(cli.State, "domain", DOMAIN)
    assert cli.load_cfg().domain == DOMAIN                                  # explicit --domain wins over both
    monkeypatch.setattr(cli.State, "home", tmp_path / "fresh")
    monkeypatch.setattr(cli.State, "domain", None)
    assert cli.load_cfg().domain == DOMAIN                                  # no saved domain: env fallback


class _FakeLLM:
    """Records the text of every S1 call and answers with no facts."""
    def __init__(self):
        self.texts = []

    def chat_json(self, system, user, schema, name):
        self.texts.append(user.split("Text:\n", 1)[1])
        return {"facts": []}


def test_long_chunks_are_windowed_or_truncated_and_counted():
    from owler.s1 import S1Extractor, windows
    from owler.schema import load_schema

    text = "".join(f"Line {i}: the Query engine depends on the Storage layer.\n" for i in range(200))   # ~11k chars
    parts = windows(text, 3500)
    assert len(parts) >= 4 and all(len(p) <= 3500 for p in parts)
    assert parts[0].startswith("Line 0:") and parts[-1].endswith("Line 199: the Query engine depends on the Storage layer.\n")
    covered = set()
    pos = 0
    for p in parts:                                   # windows are in order, overlap, and cover every character
        i = text.index(p, max(0, pos - 3500))
        covered.update(range(i, i + len(p)))
        pos = i + len(p)
    assert covered == set(range(len(text)))

    schema = load_schema(DOMAIN / "schema.yaml")
    llm = _FakeLLM()
    s1 = S1Extractor(llm, schema, max_chars=3500, overflow="window")
    s1.extract(text, None)
    assert len(llm.texts) == len(parts) and s1.windows_extra == len(parts) - 1 and s1.truncated_chunks == 0

    llm = _FakeLLM()
    s1 = S1Extractor(llm, schema, max_chars=3500, overflow="truncate")
    s1.extract(text, None)
    assert llm.texts == [text[:3500]]
    assert (s1.truncated_chunks, s1.truncated_chars) == (1, len(text) - 3500)

    llm = _FakeLLM()
    S1Extractor(llm, schema).extract("short text", None)
    assert llm.texts == ["short text"]                  # short chunks: prompt unchanged, recorded caches stay valid


def test_limits_are_configurable_validated_and_reported(tmp_path, capsys):
    with pytest.raises(ValueError, match="s1_overflow"):
        Config(s1_overflow="drop")
    cfg = Config(home=tmp_path / "h", domain=DOMAIN, s1_max_chars=900, s1_overflow="truncate", triage_max_chars=300)
    cfg.save()
    back = Config.load(tmp_path / "h")
    assert (back.s1_max_chars, back.s1_overflow, back.triage_max_chars) == (900, "truncate", 300)

    cli.warn_limits([{"s1_truncated_chunks": 2, "s1_truncated_chars": 1500, "triage_truncated": 1,
                      "triage_truncated_chars": 40}], back)
    err = capsys.readouterr().err
    assert "2 chunk(s) longer than s1_max_chars=900 were cut" in err and "1500 chars" in err
    assert "triage read only the first triage_max_chars=300" in err


def test_triage_truncation_is_counted(tmp_path):
    from owler.engine import Stats
    from owler.models import Ref

    class Cat:
        available = True
        seen: list = []  # noqa: RUF012  (test double)

        def decide(self, text, qs):
            Cat.seen.append(text)
            return {"t": {"choice": "bug", "probabilities": {"bug": 0.9}}}

    cfg = Config(home=tmp_path / "h", domain=DOMAIN, triage_max_chars=200)
    cfg.override(embed_provider="hash", embed_dim=256)
    eng = Engine(cfg, categorizer=Cat())
    try:
        eng.categorizer = Cat()                       # bypass the cache wrapper; only the counter is under test
        st = Stats()
        try:
            eng.triage(Ref("Issue", key="#1"), "C-none", "x" * 500, "R-t", st)
        except TypeError:
            pass                                        # no such chunk, so commit fails; the counter is set before it
        assert Cat.seen == ["x" * 200]
        assert (st.c["triage_truncated"], st.c["triage_truncated_chars"]) == (1, 300)
    finally:
        eng.close()


def test_key_policy_strict_for_machine_ids_loose_for_handles(golden_copy):
    """Decision 34: malformed machine IDs are quarantined; human handles are NFC-normalised, never rejected for
    non-ASCII letters."""
    import unicodedata

    from owler.engine import Stats
    from owler.models import Candidate, Ref

    eng = Engine(Config.load(golden_copy, DOMAIN), replay_only=True, decision=False)   # git log already ingested
    try:
        ch = eng.conn.execute("SELECT id, text FROM chunk LIMIT 1").fetchone()
        q = ch["text"][:20]
        for bad in (Ref("Issue", key="##12"), Ref("Commit", key="xyz123"), Ref("Decision", key="ADR-x")):
            out = eng.commit(Candidate(bad, "title", "t", quote=q, chunk_id=ch["id"]), "R-k", Stats())
            assert out.status == "quarantined" and out.reason == f"bad_key:{bad.cls}", (bad, out)

        nfd = unicodedata.normalize("NFD", "@José-Núñez")
        assert nfd != "@josé-núñez"
        assert eng.schema.check_key("Person", nfd) == "@josé-núñez"          # NFC + lower
        assert eng.schema.check_key("Person", "@bad handle!") is None        # still a pattern, just Unicode-aware
        n = eng.conn.execute("SELECT count(*) FROM entity WHERE canonical_key='@josé-núñez'").fetchone()[0]
        assert n == 1, "the git log author with a non-ASCII handle should be one Person entity"
    finally:
        eng.close()
