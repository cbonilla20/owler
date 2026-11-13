"""End-to-end validation. Four scenarios, built once from the example domain; no unit tests by design.

Offline (about 15 s): replays recorded model answers with hashing embeddings, so no server is needed.
Live (opt-in, ~5 min):  OWLER_E2E_LIVE=1 pytest -m live   -> doctor + a full run against the real models.
Pass/fail floors come from <domain>/gold.yaml, so they follow the dataset instead of hardcoded numbers.
"""

import asyncio
from collections import Counter
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from owler import query
from owler.cli import app
from owler.config import Config
from owler.engine import Engine, Stats
from owler.evaluate import evaluate
from owler.models import Candidate, Ref
from owler.sources import cas_path

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "examples" / "software-gold50"   # reference dataset (AGENT.md)


def _cfg(home: Path) -> Config:
    cfg = Config(home=home, domain=DOMAIN)
    cfg.overrides = {"embed_provider": "hash", "embed_dim": 256}      # hermetic: no embedding server
    cfg.apply_models()
    cfg.save()
    return cfg


def _open(home: Path, **kw) -> Engine:
    return Engine(Config.load(home, DOMAIN), **kw)


@pytest.fixture(scope="module")
def home(tmp_path_factory) -> Path:
    """Build the store once: every fixture file ingested with recorded S1 answers."""
    home = tmp_path_factory.mktemp("e2e") / "store"
    eng = Engine(_cfg(home), replay_only=True)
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


def test_pipeline_meets_gold_floors_and_guard_rails_hold(home):
    """Everything the gate promises, on one store: quality floors, full provenance, nothing bad gets in."""
    eng = _open(home, replay_only=True)
    try:
        res = evaluate(eng, DOMAIN / "gold.yaml")
        assert res["passed"], res["threshold_failures"]
        assert res["provenance_completeness"] == 1.0

        before = query.stats(eng)["assertions"]
        ch = eng.conn.execute("SELECT id, text FROM chunk LIMIT 1").fetchone()
        q = ch["text"][:20]
        bad = {
            "domain": Candidate(Ref("Person", key="@x"), "title", "t", quote=q, chunk_id=ch["id"]),
            "enum": Candidate(Ref("Issue", key="#99"), "issueType", "banana", quote=q, chunk_id=ch["id"]),
            "unknown_status": Candidate(Ref("Decision", key="ADR-99"), "status", "deprecated", quote=q, chunk_id=ch["id"]),
            "conflict": Candidate(Ref("Issue", key="#1"), "state", "closed", quote=q, chunk_id=ch["id"]),
            "unknown_predicate": Candidate(Ref("Issue", key="#1"), "mentions", "x", quote=q, chunk_id=ch["id"]),
            "quote_missing": Candidate(Ref("Issue", key="#1"), "label", "x", quote="this text is nowhere", chunk_id=ch["id"]),
            "self_loop": Candidate(Ref("Decision", key="ADR-3"), "supersedes", Ref("Decision", key="ADR-3"),
                                   quote=q, chunk_id=ch["id"], origin="s1"),
            "quote_too_short": Candidate(Ref("Decision", key="ADR-3"), "affects", Ref("Component", label="Gate"),
                                         quote=ch["text"][:2], chunk_id=ch["id"], origin="s1"),
            "unknown_modality": Candidate(Ref("Issue", key="#1"), "label", "x", quote=q, chunk_id=ch["id"], modality="unknown"),
            "negated": Candidate(Ref("Issue", key="#1"), "label", "x", quote=q, chunk_id=ch["id"], modality="negated"),
        }
        for name, cand in bad.items():
            out = eng.commit(cand, "R-e2e", Stats())
            assert out.status == "quarantined", f"{name} was not stopped: {out}"
        assert query.stats(eng)["assertions"] == before
        assert "deprecated" not in eng.schema.predicates["status"].enum          # the schema never grows by itself

        # read surfaces cannot reach outside the store
        with pytest.raises(ValueError, match="SERVICE"):
            query.sparql(eng, 'SELECT * WHERE { SERVICE <http://localhost:9/x> { ?s ?p ?o } }')
        cfg = Config(embed_provider="hash", embed_dim=256)                       # explicit values beat models.yaml
        assert (cfg.embed_provider, cfg.embed_dim) == ("hash", 256)

        # time travel: a retraction hides the fact now, not in the past
        q_state = "SELECT ?s ?o WHERE { ?s o:state ?o }"
        n = len(query.sparql(eng, q_state)["rows"])
        a = eng.conn.execute("SELECT id FROM assertion WHERE predicate='state' LIMIT 1").fetchone()
        eng.conn.execute("UPDATE assertion SET retracted_at=CAST('2999-01-01' AS TIMESTAMP) WHERE id=?", (a["id"],))
        assert len(query.sparql(eng, q_state)["rows"]) == n - 1
        assert len(query.sparql(eng, q_state, as_of="2998-01-01")["rows"]) == n
    finally:
        eng.close()


def test_agent_cli_contract_and_parquet_roundtrip_and_tamper(home, tmp_path):
    """The CLI is the agent surface: JSON out, stable exit codes; a Parquet snapshot restores a verifiable copy."""
    run = CliRunner().invoke
    base = ["--home", str(home), "--domain", str(DOMAIN), "--json"]
    assert json.loads(run(app, base + ["stats"]).stdout)["assertions"] > 0
    assert run(app, base + ["verify"]).exit_code == 0
    assert run(app, base + ["entity", "definitely-not-an-entity"]).exit_code == 1
    assert run(app, base + ["sql", "select 1"]).exit_code == 0
    assert run(app, base + ["sql", "select * from read_csv('/etc/hosts')"]).exit_code == 1     # no file access from SQL
    assert run(app, base + ["sql", "drop table entity"]).exit_code == 1
    hit = json.loads(run(app, base + ["search", "storage"]).stdout)
    assert hit["results"], "search found nothing"
    rows = json.loads(run(app, base + ["sql", "select e.canonical_key k from entity e join assertion a on a.subject=e.id "
                                       "where e.canonical_key is not null limit 1"]).stdout)["rows"]
    key = rows[0]["k"]
    ent = json.loads(run(app, base + ["entity", key]).stdout)
    assert ent["entity"]["key"] == key and ent["outgoing"], "entity view has no facts"
    assert all(o["evidence"] for o in ent["outgoing"]), "a fact without evidence"

    snap = tmp_path / "snap"
    assert run(app, base + ["export", "--out", str(snap), "--format", "parquet"]).exit_code == 0
    restored = tmp_path / "restored"
    _cfg(restored)
    base2 = ["--home", str(restored), "--domain", str(DOMAIN), "--json"]
    assert run(app, base2 + ["import-parquet", str(snap)]).exit_code == 0
    v = json.loads(run(app, base2 + ["verify"]).stdout)
    assert v["provenance_completeness"] == 1.0

    # tamper with a stored source: verification must notice
    eng = _open(restored, read_only=True)
    sha = eng.conn.execute("SELECT sha256 FROM source WHERE kind='github_issues'").fetchone()["sha256"]
    path = cas_path(eng.cfg, sha)
    eng.close()
    path.write_bytes(path.read_bytes().replace(b"Login fails", b"Login WORKS"))
    assert json.loads(run(app, base2 + ["verify"]).stdout)["provenance_completeness"] < 1.0


def test_mcp_server_over_stdio_serves_grounded_answers(home):
    """What a coding agent sees: tool list, a search, and an entity view whose facts carry evidence."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "owler.cli", "--home", str(home), "--domain", str(DOMAIN), "mcp"],
            env={**os.environ, "OWLER_LLM_KEY": os.environ.get("OWLER_LLM_KEY", "x")}, cwd=str(ROOT))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            assert {"owler_search", "owler_entity", "owler_evidence", "owler_sparql", "owler_lineage"} <= tools, tools
            res = await s.call_tool("owler_search", {"text": "storage"})
            assert not res.is_error and json.loads(res.content[0].text)["results"]
            # a refused write path: the server is read-only
            assert not any(t.startswith(("ingest", "owler_ingest")) for t in tools)

    asyncio.run(asyncio.wait_for(go(), 60))


def test_lineage_and_evidence_scopes_return_verified_rationale(home, tmp_path):
    """'What did we choose and why' in one call: the supersedes chain with each decision's verified document,
    including sections no fact points into (alternatives considered). Tampered sources are flagged, not served."""
    eng = _open(home, read_only=True)
    r = query.lineage(eng, "ADR-7")
    assert r["current"] == ["ADR-10"]
    chain = {n["entity"]["key"]: n for n in r["chain"]}
    assert [n["entity"]["key"] for n in r["chain"]] == ["ADR-10", "ADR-7", "ADR-3"]
    assert chain["ADR-10"]["supersedes"] == ["ADR-7"] and chain["ADR-3"]["supersedes_by"] == ["ADR-7"]
    assert all(n["document"]["verified"] for n in r["chain"])
    text = lambda k: " ".join(s["text"] for s in chain[k]["document"]["sections"])
    assert "LanceDB" in text("ADR-10")                       # alternatives: no assertion anchors there
    assert "blocks offline work" in text("ADR-7")            # why ADR-3 was left behind
    aid = chain["ADR-10"]["title"]["assertion_id"]
    sec = query.evidence(eng, aid, scope="section")["evidence"][0]
    assert sec["verified"] and sec["section"]["text"].startswith("# ADR-10")
    doc = query.evidence(eng, aid, scope="document")
    assert len(doc["documents"]) == 1 and "Alternatives considered" in doc["documents"][0]["sections"][3]["text"]
    assert "error" in query.evidence(eng, aid, scope="paragraph") and "error" in query.lineage(eng, "ADR-7", "nope")
    sha = eng.conn.execute("SELECT s.sha256 FROM source s WHERE s.uri LIKE '%adr-0007%'").fetchone()["sha256"]
    eng.close()

    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    eng = _open(copy, read_only=True)
    path = cas_path(eng.cfg, sha)
    path.write_bytes(path.read_bytes().replace(b"blocks offline", b"enables offline"))
    r = {n["entity"]["key"]: n for n in query.lineage(eng, "ADR-10")["chain"]}
    assert r["ADR-7"]["document"] == {"source": r["ADR-7"]["document"]["source"], "verified": False}
    assert r["ADR-10"]["document"]["verified"]
    eng.close()


def test_sparql_view_speaks_prov_and_dcterms(home):
    """Standard vocabularies in the derived view only: dcterms/prov terms from `same_as`, and a PROV chain from
    each assertion to its quote and source. The own `o:` terms still answer, so existing queries are unchanged."""
    eng = _open(home, read_only=True)
    q = lambda s: query.sparql(eng, s, limit=1000)["rows"]
    own = q("SELECT ?a ?b WHERE { ?x o:supersedes ?y . ?x o:key ?a . ?y o:key ?b }")
    std = q("SELECT ?a ?b WHERE { ?x dcterms:replaces ?y . ?x dcterms:identifier ?a . ?y dcterms:identifier ?b }")
    assert own and sorted(map(str, own)) == sorted(map(str, std))
    assert q("SELECT ?p WHERE { ?p a prov:Agent ; a schema:Person ; a o:Person }")
    rows = q("""SELECT ?quote ?uri WHERE {
        ?x o:key "ADR-7" . ?st rdf:subject ?x ; rdf:predicate o:supersedes ; prov:wasDerivedFrom ?ev ;
            prov:generatedAtTime ?t ; prov:wasGeneratedBy ?run .
        ?ev prov:value ?quote ; prov:wasQuotedFrom ?src . ?src dcterms:source ?uri }""")
    assert rows and all("ADR-3" in r["quote"] and "adr-0007" in r["uri"] for r in rows), rows
    n_live = eng.conn.execute("SELECT count(*) FROM assertion WHERE status='accepted' AND retracted_at IS NULL").fetchone()[0]
    assert len(q("SELECT ?s WHERE { ?s a rdf:Statement }")) == n_live
    eng.close()


def test_full_graph_check_finds_what_the_delta_gate_cannot(home, tmp_path):
    """The gate sees one candidate and its 1-hop neighbours. Drift after ingest (merges joining two values,
    retractions emptying a required predicate) needs the full pass. 20 planted violations, all found, nothing else."""
    from owler.ids import new_id

    eng = _open(home, read_only=True)
    base = query.graph_check(eng)               # clean after ingest; an earlier test's retraction shows up here
    eng.close()
    assert set(base["by_kind"]) <= {"missing_required"}, base
    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    eng = _open(copy)
    live = "status='accepted' AND retracted_at IS NULL"
    titled = [r["subject"] for r in eng.conn.execute(
        f"SELECT subject FROM assertion WHERE predicate='title' AND {live} ORDER BY subject LIMIT 10").fetchall()]
    for sid in titled:                                          # a second value for a one-value predicate
        eng.conn.execute("INSERT INTO assertion(id, namespace, subject, predicate, object, object_is_entity, kind, status,"
                         " schema_ver, origin) VALUES(?,?,?,?,?,false,'fact','accepted','1','s0')",
                         (new_id("A"), eng.cfg.namespace, sid, "title", "planted second title"))
    stated = [r["id"] for r in eng.conn.execute(
        f"SELECT id FROM assertion WHERE predicate='state' AND {live} ORDER BY subject DESC LIMIT 10").fetchall()]
    eng.conn.execute("UPDATE assertion SET retracted_at=now() WHERE id IN (SELECT unnest(?::VARCHAR[]))", (stated,))
    r = query.graph_check(eng)
    eng.close()
    assert not r["conforms"] and r["violations"] == base["violations"] + 20, (base["by_kind"], r["by_kind"])
    assert r["by_kind"] == {"conflict": 10, "missing_required": 10 + base["violations"]}
    assert {v["entity"]["id"] for v in r["results"] if v["kind"] == "conflict"} == set(titled)
    assert all(v["predicate"] == "state" for v in r["results"] if v["kind"] == "missing_required")
    out = CliRunner().invoke(app, ["--home", str(copy), "--domain", str(DOMAIN), "--json", "check-graph"])
    assert out.exit_code == 2 and json.loads(out.stdout)["violations"] == base["violations"] + 20


def test_scheduled_graph_check_runs_only_after_reviews_or_schema_edits(home, tmp_path):
    """Decision 59: check-graph saves its result and a fingerprint (schema, shapes_extra, accepted reviews);
    `--if-needed` skips while the fingerprint is unchanged, so a schedule can call it often."""
    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    (copy / query.GRAPH_CHECK_FILE).unlink(missing_ok=True)
    cli_args = ["--home", str(copy), "--domain", str(DOMAIN), "--json"]
    eng = _open(copy)
    assert query.stats(eng)["graph_check"] == {"checked": False, "stale": True}
    first = query.graph_check(eng, if_needed=True)
    assert "skipped" not in first and query.graph_check_state(eng)["stale"] is False
    again = query.graph_check(eng, if_needed=True)
    assert again["skipped"] and again["violations"] == first["violations"]
    pid = eng.conn.execute("SELECT id FROM proposal WHERE status='pending' LIMIT 1").fetchone()["id"]
    eng.conn.execute("UPDATE proposal SET status='accepted', decided_at=now() WHERE id=?", (pid,))   # a review
    assert query.graph_check_state(eng)["stale"] is True
    assert "skipped" not in query.graph_check(eng, if_needed=True)
    eng.schema.classes["Component"].description += " (edited)"                                  # a schema edit
    assert query.graph_check_state(eng)["stale"] is True
    eng.close()
    out = CliRunner().invoke(app, [*cli_args, "check-graph", "--if-needed"])  # the edit was in memory only
    r = json.loads(out.stdout)
    assert r["skipped"] and out.exit_code == (0 if r["conforms"] else 2)


def test_cli_works_from_any_folder(tmp_path, monkeypatch):
    """The CLI does not depend on the Owler checkout or the current folder: the project you are in decides WHERE
    (store, domain), the user config decides HOW (key, models). Only OWLER_* keys are read from any .env."""
    from owler import paths

    proj, user, other = tmp_path / "some-project", tmp_path / "cfg", tmp_path / "elsewhere"
    for d in (proj, user, other):
        d.mkdir()
    (proj / ".env").write_text("OWLER_HOME=.owler-here\nUNRELATED_SECRET=leak\nexport OWLER_LLM_JSON=free\n")
    (proj / "models.yaml").write_text("roles: {s1_extractor: nope}\nengines: {}\n")   # untrusted: must be ignored
    (user / ".env").write_text("OWLER_LLM_KEY=from-user-config\nOWLER_HOME=/must/not/win\n")
    for k in ("OWLER_HOME", "OWLER_DOMAIN", "OWLER_LLM_KEY", "OWLER_LLM_JSON", "OWLER_MODELS", "UNRELATED_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OWLER_CONFIG_DIR", str(user))
    monkeypatch.chdir(proj)
    before = dict(os.environ)
    try:                                       # load_env writes os.environ directly: restore it for later tests
        paths.load_env()
        loaded = dict(os.environ)
    finally:
        os.environ.clear()
        os.environ.update(before)
    assert loaded["OWLER_HOME"] == ".owler-here" and loaded["OWLER_LLM_KEY"] == "from-user-config"
    assert loaded["OWLER_LLM_JSON"] == "free" and "UNRELATED_SECRET" not in loaded
    assert proj / "models.yaml" not in paths.models_candidates()

    env = {k: v for k, v in os.environ.items() if k not in ("OWLER_HOME", "OWLER_DOMAIN", "UNRELATED_SECRET")}
    run = lambda cwd, *a: subprocess.run([sys.executable, "-m", "owler.cli", "--json", *a], cwd=cwd, env=env,
                                         capture_output=True, text=True, timeout=120)
    r = run(proj, "init", "--domain", str(DOMAIN), "--embed-provider", "hash", "--embed-dim", "256",
            "--decision-model", "none")
    assert r.returncode == 0, r.stderr
    store = proj / ".owler-here"                                   # from ./.env, not from the user config
    saved = json.loads((store / "config.json").read_text())
    assert saved["domain"] == str(DOMAIN.resolve()) and Path(saved["home"]).is_absolute()
    r = run(proj, "ingest", str(DOMAIN / "data" / "issues.json"), "--kind", "github_issues", "--no-decision")
    assert r.returncode == 0, r.stderr
    r = run(other, "--home", str(store), "stats")                 # another folder, no --domain: still the same store
    assert r.returncode == 0 and json.loads(r.stdout)["assertions"] > 0, r.stderr
    assert not (other / ".owler").exists()


def test_ingestion_report_accounts_for_every_candidate(home, tmp_path):
    """The report a new domain gets after ingest: every accepted S1 fact with its quote and file, every refused
    candidate under one reason, and the counts agree with the store."""
    from owler import report

    eng = _open(home, read_only=True)
    r = report.build(eng, examples=2)
    n_s1 = eng.conn.execute("SELECT count(*) FROM assertion WHERE origin='s1' AND kind='fact' AND status='accepted' "
                            "AND retracted_at IS NULL").fetchone()[0]
    n_obs = eng.conn.execute("SELECT count(*) FROM assertion WHERE origin='s1' AND kind!='fact' AND status='accepted' "
                             "AND retracted_at IS NULL").fetchone()[0]
    n_q = eng.conn.execute("SELECT count(*) FROM proposal WHERE kind='quarantine'").fetchone()[0]
    eng.close()
    assert len(r["accepted_s1"]) == n_s1 + n_obs and r["totals"]["refused"] == n_q
    assert sum(g["count"] for g in r["refused_by_reason"]) == n_q
    assert all(a["quote"] and a["source"] for a in r["accepted_s1"])
    assert any(g["reason"] == "non_factual" for g in r["refused_by_reason"])          # the gold set routes 15+
    adr = report.build(_open(home, read_only=True), sources=["adr-0010"])
    assert adr["scope"]["sources"] == 1 and all(a["source"].startswith("adr-0010") for a in adr["accepted_s1"])
    out = tmp_path / "report.md"
    res = CliRunner().invoke(app, ["--home", str(home), "--domain", str(DOMAIN), "report", "--out", str(out)])
    assert res.exit_code == 0 and out.read_text().startswith("# Owler ingestion report")
    assert "## Refused, by reason" in out.read_text()


def test_review_correct_and_relabel_rerun_every_check(home, tmp_path):
    """A refused candidate that is right in substance but wrong in form is corrected, not overridden: the corrected
    fact passes the whole commit again and is stored as origin `review`, never as model output."""
    from owler import report, review

    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    eng = _open(copy)
    q = "Issue #18 asked for per-team mappers, and ADR-14 answered it with the Mapper registry."
    ch = next(r for r in eng.conn.execute("SELECT id, text FROM chunk") if q in r["text"])
    bad = Candidate(Ref("Issue", key="#18"), "affects", Ref("Decision", key="ADR-14"), quote=q, origin="s1",
                    chunk_id=ch["id"])                        # the framing an extractor produced in an earlier run
    assert eng.commit(bad, "R-test", Stats()).reason.startswith("gate")
    pid = eng.conn.execute("SELECT id FROM proposal WHERE run_id='R-test'").fetchone()["id"]
    n_props = eng.conn.execute("SELECT count(*) FROM proposal").fetchone()[0]
    with pytest.raises(review.ReviewError, match="refused"):        # still a Issue subject: the gate refuses it
        review.correct(eng, pid, "t", "wrong fix", predicate="supersedes")
    with pytest.raises(review.ReviewError, match="quote_not_in_source"):
        review.correct(eng, pid, "t", "bad quote", subject="Decision:ADR-14", obj="Component:Mapper registry",
                       quote="ADR-14 replaced every mapper")
    with pytest.raises(review.ReviewError, match="note"):
        review.correct(eng, pid, "t", None, subject="Decision:ADR-14")
    assert eng.conn.execute("SELECT count(*) FROM proposal").fetchone()[0] == n_props    # failed tries leave no trace
    r = review.correct(eng, pid, "t", "the decision, not the issue, affects the registry",
                       subject="Decision:ADR-14", predicate="affects", obj="Component:Mapper registry")
    assert r["status"] == "accepted" and r["was"]["reason"].startswith("gate")
    row = eng.conn.execute("SELECT status, decision_note FROM proposal WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "accepted" and '"subject": "Decision:ADR-14"' in row["decision_note"]
    if r["commit"] == "duplicate":                 # the extractor already found it: the correction adds evidence only
        assert eng.conn.execute("SELECT count(*) FROM evidence WHERE assertion_id=? AND quote=?",
                                (r["assertion"], q)).fetchone()[0] == 1

    q2 = "The Search index lives inside the Storage layer"   # containment, which ADR extraction does not expose
    ch2 = next(r for r in eng.conn.execute("SELECT id, text FROM chunk") if q2 in r["text"])
    bad2 = Candidate(Ref("Component", label="Search index"), "affects", Ref("Component", label="Storage layer"),
                     quote=q2, origin="s1", chunk_id=ch2["id"])
    assert eng.commit(bad2, "R-test2", Stats()).reason.startswith("gate")
    pid2 = eng.conn.execute("SELECT id FROM proposal WHERE run_id='R-test2'").fetchone()["id"]
    r2 = review.correct(eng, pid2, "t", "containment, from the core schema", predicate="partOf")
    assert r2["commit"] == "accepted"
    assert eng.conn.execute("SELECT origin FROM assertion WHERE id=?", (r2["assertion"],)).fetchone()["origin"] == "review"
    rep = report.build(eng)
    assert any("Search index partOf Component:Storage layer" in x["fact"] for x in rep["accepted_by_review"])
    assert not any(x["assertion_id"] == r2["assertion"] for x in rep["accepted_s1"])

    rl = review.relabel(eng, "Component:Query engine", "Query service", "t", "readable name")
    assert rl["old"] == "Query engine" and query.find_entity(eng, "Query engine", "Component")["id"] == rl["entity"]
    with pytest.raises(review.ReviewError, match="merge them"):
        review.relabel(eng, "Component:Query service", "Storage layer", "t")
    eng.close()
    out = CliRunner().invoke(app, ["--home", str(copy), "--domain", str(DOMAIN), "--json", "review", "correct", "NOPE",
                                   "--subject", "Decision:ADR-1", "--note", "x"])
    assert out.exit_code == 1


def test_core_schema_and_per_source_extraction_scope(tmp_path):
    """A domain extends the shipped core; its own definitions win. A source that lists its predicates shows the
    extractor only those and the classes they use; `s1: true` keeps the original prompt."""
    from owler.s1 import output_schema, schema_card
    from owler.schema import load_schema

    s = load_schema(DOMAIN / "schema.yaml")
    assert {"Concept", "partOf", "informs"} <= set(s.classes) | set(s.predicates)
    assert "software system" in s.classes["Component"].description           # the domain's wording, not core's
    adr = s.sources["adr"].s1
    card = schema_card(s, adr)
    assert "- Decision" in card and "- Person" not in card and "partOf" not in card
    assert output_schema(s, adr)["properties"]["facts"]["items"]["properties"]["predicate"]["enum"] == adr
    assert "- Person" in schema_card(s) and "partOf" in schema_card(s)        # None = every class and s1 predicate
    (tmp_path / "schema.yaml").write_text("version: x\nextends: [nope]\nclasses: {}\npredicates: {}\n")
    with pytest.raises(ValueError, match="not a shipped schema"):
        load_schema(tmp_path / "schema.yaml")
    (tmp_path / "schema.yaml").write_text("version: x\nextends: [core]\nclasses: {}\npredicates: {}\n"
                                          "sources: {doc: {format: markdown, s1: [title]}}\n")
    with pytest.raises(ValueError, match="s1 predicate title undefined"):
        load_schema(tmp_path / "schema.yaml")


def test_discovery_mode_turns_misfits_into_schema_suggestions(home, tmp_path):
    """--discover gives the extractor an exit ('other' relation, 'Other' class). Those candidates are still checked
    (quote, modality) and always go to review as schema_gap; the report groups them into suggested additions."""
    from owler import report
    from owler.s1 import DISCOVER

    copy = tmp_path / "store"
    shutil.copytree(home, copy)
    eng = _open(copy)
    doc = ("# ADR-99: Try discovery\n\nStatus: Accepted\n\n## Decision\nThe Search index is part of the Storage "
           "layer. The Gate is part of the Ingestion service. The patience principle shapes the Query engine.\n")
    seen = {}

    def fake(system, user, schema, name="out"):
        seen["system"], seen["schema"] = system, schema
        if "Search index" not in user:                     # the heading chunk states nothing
            return {"facts": []}
        f = lambda sc, s, p, oc, o, q, rel="", sk="", ok="", m="factual": dict(
            subject_class=sc, subject=s, predicate=p, object_class=oc, object=o, quote=q, modality=m,
            relation=rel, subject_kind=sk, object_kind=ok)
        return {"facts": [
            f("Component", "Search index", "other", "Component", "Storage layer",
              "The Search index is part of the Storage layer", rel="is part of"),
            f("Component", "Gate", "other", "Component", "Ingestion service",
              "The Gate is part of the Ingestion service", rel="part of"),
            f("Other", "patience principle", "other", "Component", "Query engine",
              "The patience principle shapes the Query engine", rel="shapes", sk="principle"),
            f("Component", "Gate", "other", "Component", "Query engine", "The Gate feeds the Query engine", rel="feeds"),
            f("Component", "Gate", "other", "Component", "Storage layer", "The Gate is part of the Storage layer",
              rel="is part of", m="hypothetical"),
        ]}
    disc = eng.discoverer()                          # the s1_discoverer role when models.yaml binds one
    assert disc.llm.cfg.llm_model == (eng.cfg.discover_model or eng.cfg.llm_model)
    disc.llm.chat_json = fake
    before = eng.conn.execute("SELECT count(*) FROM assertion").fetchone()[0]
    eng.ingest_bytes(doc.encode(), "file:adr-0099-try.md", "adr", discover=True)
    assert DISCOVER in seen["system"]
    item = seen["schema"]["properties"]["facts"]["items"]
    assert "other" in item["properties"]["predicate"]["enum"] and "relation" in item["required"]
    reasons = Counter(json.loads(r["payload"])["reason"] for r in eng.conn.execute(
        "SELECT payload FROM proposal WHERE run_id IN (SELECT id FROM run WHERE params LIKE '%adr-0099%')"))
    assert reasons == {"schema_gap": 3, "quote_not_in_source": 1, "non_factual:hypothetical": 1}, reasons
    assert eng.conn.execute("SELECT count(*) FROM assertion WHERE predicate='other'").fetchone()[0] == 0
    assert eng.conn.execute("SELECT count(*) FROM assertion").fetchone()[0] >= before   # S0 title/status may land
    r = report.build(eng, sources=["adr-0099"])
    sp = {p["relation"]: p for p in r["schema_suggestions"]["predicates"]}
    assert sp["part of"]["count"] == 2 and sp["shapes"]["count"] == 1 and "feeds" not in sp
    assert r["schema_suggestions"]["classes"][0]["kind"] == "principle"
    assert r["hints"][0].startswith("Discovery: 3 candidates")
    assert "## Possible schema additions (discovery)" in report.to_markdown(r)
    eng.close()


DIAGRAM_DOC = """# Architecture

The API serves the web app.

```mermaid
flowchart LR
    api["API server"]
    subgraph tools["Agent tools"]
        t1["web_search, news_search<br/>web_extract"]
    end
    db[("Postgres<br/>history, news")]
    api --> db
    api -.-> tools
```

```
src/
├── core/
│   ├── engine.py    # the engine
│   └── gate.py
└── cli.py
```
"""


def test_diagram_and_tree_blocks_are_parsed_not_guessed(tmp_path):
    """Mermaid flowcharts and folder trees are read by a parser (S0): labels as names, arrows as dependsOn,
    subgraphs, list boxes and tree nesting as partOf. The extractor gets the text with those blocks blanked out."""
    import yaml as _yaml

    dom = tmp_path / "dom"
    shutil.copytree(DOMAIN, dom, ignore=shutil.ignore_patterns("data", "s1_cache.jsonl", "__pycache__"))
    sch = _yaml.safe_load((dom / "schema.yaml").read_text())
    sch["sources"]["doc"] = {"format": "markdown", "s1": ["dependsOn"], "blocks": True}
    (dom / "schema.yaml").write_text(_yaml.safe_dump(sch, sort_keys=False))
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256))
    seen = []
    eng.llm.chat_json = lambda system, user, schema, name="out": seen.append(user) or {"facts": []}
    r = eng.ingest_bytes(DIAGRAM_DOC.encode(), "file:arch.md", "doc")
    assert seen and all("-->" not in u and "├──" not in u for u in seen)        # blocks hidden from the extractor
    assert any("The API serves the web app." in u for u in seen)                 # prose still extracted
    got = {(r["sl"], r["p"], r["ol"]) for r in eng.conn.execute(
        "SELECT s.label sl, a.predicate p, o.label ol FROM assertion a JOIN entity s ON s.id=a.subject "
        "JOIN entity o ON o.id=a.object WHERE a.origin='s0'").fetchall()}
    want = {("API server", "dependsOn", "Postgres"), ("API server", "dependsOn", "Agent tools"),
            ("web_search", "partOf", "Agent tools"), ("news_search", "partOf", "Agent tools"),
            ("web_extract", "partOf", "Agent tools"), ("core", "partOf", "src"), ("engine.py", "partOf", "core"),
            ("gate.py", "partOf", "core"), ("cli.py", "partOf", "src")}
    assert got == want, got ^ want
    assert not any(p == "dependsOn" and "search" in s for s, p, o in got)        # no sibling "dependencies"
    assert r["block_facts"] == len(want) and query.verify(eng)["provenance_completeness"] == 1.0
    eng.ingest_bytes(DIAGRAM_DOC.replace("\n", "\r\n").encode(), "file:arch-crlf.md", "doc")   # Windows line endings
    assert len(eng.conn.execute("SELECT DISTINCT a.subject, a.predicate, a.object FROM assertion a "
                                "WHERE a.origin='s0'").fetchall()) == len(want)    # same facts, found again
    from owler.sources import chunk_blob
    long_doc = "# T\n\n```mermaid\nflowchart LR\n" + "".join(f"    n{i} --> n{i + 1}\n\n# note {i}\n" for i in range(200)) + "```\n"
    chunks = chunk_blob("markdown", long_doc)                  # long, with blank lines and '#' lines inside
    assert all(c.count("```") % 2 == 0 for c, _ in chunks) and sum("```mermaid" in c for c, _ in chunks) == 1
    (tmp_path / "bad.yaml").write_text("version: x\nclasses: {}\npredicates: {}\nsources: {d: {format: markdown, blocks: true}}\n")
    from owler.schema import load_schema
    with pytest.raises(ValueError, match="blocks: true needs"):
        load_schema(tmp_path / "bad.yaml")
    eng.close()


def test_quote_matching_ignores_markdown_emphasis_but_stores_source_text(tmp_path):
    """A model that drops *italics* or `code` marks from a quote still quotes the source; the evidence keeps the
    source's exact span (markup included), so verify still compares byte for byte. Text that is not there fails."""
    from owler.engine import locate_quote

    src = 'Rules:\n- *"Buy what rises."* — momentum evidence → `Momentum Screener`\n- `trade_quality` scores trades\n'
    for q, want in [('"Buy what rises." — momentum evidence → Momentum Screener',
                     '"Buy what rises."* — momentum evidence → `Momentum Screener'),   # ends on text, not markup
                    ("trade_quality scores trades", "trade_quality` scores trades"),
                    ("Buy what   rises.", "Buy what rises.")]:
        s = locate_quote(src, q)
        assert s and src[s[0]:s[1]] == want, (q, s and src[s[0]:s[1]])
    assert locate_quote(src, "Buy what falls.") is None and locate_quote(src, "***") is None


@pytest.mark.live
@pytest.mark.skipif(not os.environ.get("OWLER_E2E_LIVE"), reason="live models: set OWLER_E2E_LIVE=1")
def test_live_stack_doctor_and_full_run(tmp_path):
    """Validation stage only: real oMLX models + Sol on the GPU. Slow by nature (reasoning-free S1, ~4 min)."""
    env = {**os.environ}
    doc = subprocess.run([sys.executable, "-m", "owler.cli", "--json", "doctor"], capture_output=True, text=True,
                         cwd=ROOT, env=env, timeout=120)
    assert doc.returncode == 0, doc.stdout[-800:]
    out = subprocess.run([sys.executable, "-m", "owler.cli", "--json", "--home", str(tmp_path), "demo", "--live"],
                         capture_output=True, text=True, cwd=ROOT, env=env, timeout=1500)
    d = json.loads(out.stdout)
    assert d["eval"]["passed"], d["eval"]["threshold_failures"]
