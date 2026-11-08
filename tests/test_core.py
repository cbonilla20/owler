import json

from conftest import DATA, DOMAIN
from typer.testing import CliRunner

from owler import query
from owler.cli import app
from owler.engine import Stats, locate_quote
from owler.models import Candidate, Ref
from owler.schema import load_schema, to_shacl
from owler.sources import cas_path


def test_schema_compiles_to_shacl():
    s = load_schema(DOMAIN / "schema.yaml")
    assert len(to_shacl(s)) > 20
    assert s.extract_key("Decision", "ADR-0003: Use PostgreSQL") == "ADR-3"
    assert s.normalize_key("Issue", "#007") == "#7"
    assert s.normalize_key("Issue", "ADR-3") is None


def test_s0_ingest_has_full_provenance_and_answers_cqs(loaded):
    v = query.verify(loaded)
    assert v["provenance_completeness"] == 1.0 and v["assertions"] > 40
    res = {r["id"]: r["passed"] for r in query.run_cqs(loaded)["results"]}
    for cq in ("cq01", "cq02", "cq03", "cq04", "cq06"):
        assert res[cq], cq


def test_ingest_is_idempotent(loaded):
    before = query.stats(loaded)["assertions"]
    again = loaded.ingest_file(DATA / "issues.json", "github_issues")
    assert again["status"] == "unchanged"
    forced = loaded.ingest_file(DATA / "issues.json", "github_issues", force=True)
    assert query.stats(loaded)["assertions"] == before          # no duplicate assertions
    assert forced.get("duplicate_same_evidence", 0) > 0          # no duplicate evidence


def test_gate_rejects_domain_range_and_enum(loaded):
    run, st = "R-test", Stats()
    ch = loaded.conn.execute("SELECT id FROM chunk LIMIT 1").fetchone()["id"]
    q = loaded.conn.execute("SELECT text FROM chunk WHERE id=?", (ch,)).fetchone()["text"][:20]
    bad = [
        Candidate(Ref("Person", key="@x"), "title", "t", quote=q, chunk_id=ch),                      # domain
        Candidate(Ref("Issue", key="#1"), "fixes", Ref("Issue", key="#2"), quote=q, chunk_id=ch),    # domain (Issue)
        Candidate(Ref("Issue", key="#1"), "authoredBy", Ref("Issue", key="#2"), quote=q, chunk_id=ch),  # range
        Candidate(Ref("Issue", key="#99"), "issueType", "banana", quote=q, chunk_id=ch),             # enum
    ]
    for c in bad:
        assert loaded.commit(c, run, st).status == "quarantined"
    assert query.stats(loaded)["proposals_pending"] >= 4


def test_functional_conflict_is_quarantined_not_overwritten(loaded):
    ch = loaded.conn.execute("SELECT id, text FROM chunk WHERE text LIKE '%\"number\": 1,%' LIMIT 1").fetchone()
    c = Candidate(Ref("Issue", key="#1"), "state", "closed", quote=ch["text"][:30], chunk_id=ch["id"])
    out = loaded.commit(c, "R-test", Stats())
    assert out.status == "quarantined" and out.reason.startswith("conflict")
    e = query.entity_view(loaded, "#1")
    assert [o["object"] for o in e["outgoing"] if o["predicate"] == "state"] == ["open"]


def test_quote_must_exist_in_source(loaded):
    ch = loaded.conn.execute("SELECT id FROM chunk LIMIT 1").fetchone()["id"]
    c = Candidate(Ref("Issue", key="#1"), "label", "bug", quote="this text is not in the source", chunk_id=ch)
    assert loaded.commit(c, "R-test", Stats()).reason == "quote_not_in_source"
    assert locate_quote("a  b\nc", "a b c") == (0, 6)   # whitespace-insensitive


def test_verify_detects_tampered_source(loaded):
    src = loaded.conn.execute("SELECT sha256 FROM source WHERE kind='github_issues'").fetchone()["sha256"]
    p = cas_path(loaded.cfg, src)
    p.write_bytes(p.read_bytes().replace(b"Login fails", b"Login WORKS"))
    v = query.verify(loaded)
    assert v["provenance_completeness"] < 1.0 and v["bad_evidence"]


def test_bitemporal_as_of(loaded):
    q = "SELECT ?s ?o WHERE { ?s o:state ?o }"
    n = len(query.sparql(loaded, q)["rows"])
    a = loaded.conn.execute("SELECT id FROM assertion WHERE predicate='state' LIMIT 1").fetchone()
    loaded.conn.execute("UPDATE assertion SET retracted_at=CAST('2999-01-01' AS TIMESTAMP) WHERE id=?", (a["id"],))
    assert len(query.sparql(loaded, q)["rows"]) == n - 1                         # live view: retracted is gone
    assert len(query.sparql(loaded, q, as_of="2998-01-01")["rows"]) == n          # time travel: it was still believed
    assert len(query.sparql(loaded, q, as_of="2000-01-01")["rows"]) == 0          # before anything was recorded


def test_sparql_and_export(loaded, tmp_path):
    r = query.sparql(loaded, 'SELECT ?k WHERE { ?i a o:Issue ; o:key ?k } ORDER BY ?k')
    assert len(r["rows"]) == 18
    assert query.export_nquads(loaded, tmp_path / "x.nq") > 40


def test_alias_resolution_merges_name_variants(eng):
    from owler.align import norm_alias
    assert norm_alias("Acme Corporation, Inc.") == norm_alias("ACME Corp") == "acme"
    eng.conn.execute("BEGIN")
    eng._create_entity("E1", "Component", None, "Storage layer", eng.resolver.vector("Storage layer"), "R")
    eng.conn.execute("COMMIT")
    assert eng.resolver.resolve("Component", None, "storage layer").entity_id == "E1"
    near = eng.resolver.resolve("Component", None, "Storage layers")
    assert near.how in ("embedding", "propose_new", "alias")   # never silently a brand-new unrelated entity


def test_cli_json_and_exit_codes(tmp_path):
    r = CliRunner()
    home = str(tmp_path / "h")
    base = ["--home", home, "--domain", str(DOMAIN), "--json"]
    out = r.invoke(app, base + ["init", "--domain", str(DOMAIN), "--embed-provider", "hash", "--embed-dim", "256",
                                "--decision-model", "none"])
    assert out.exit_code == 0 and json.loads(out.stdout)["classes"]
    out = r.invoke(app, base + ["ingest", str(DATA / "issues.json"), "--kind", "github_issues", "--no-decision"])
    assert out.exit_code == 0 and json.loads(out.stdout)["ingested"][0]["accepted"] > 30
    assert r.invoke(app, base + ["verify"]).exit_code == 0
    assert r.invoke(app, base + ["cq"]).exit_code == 2          # ADR-dependent CQs fail: nothing ingested for them
    assert r.invoke(app, base + ["entity", "nope"]).exit_code == 1
    out = r.invoke(app, base + ["entity", "#3"])
    assert json.loads(out.stdout)["entity"]["key"] == "#3"


def test_smoke_replay_passes_offline():
    out = CliRunner().invoke(app, ["--json", "smoke"])
    assert out.exit_code == 0, out.stdout
    d = json.loads(out.stdout)
    assert d["passed"] and d["provenance_completeness"] == 1.0


def test_unknown_status_value_goes_to_proposals_not_schema(loaded):
    """A decision with 'Status: Deprecated' (not in the enum) must be quarantined; the schema never grows."""
    ch = loaded.conn.execute("SELECT id, text FROM chunk LIMIT 1").fetchone()
    c = Candidate(Ref("Decision", key="ADR-15"), "status", "deprecated", quote=ch["text"][:20], chunk_id=ch["id"])
    out = loaded.commit(c, "R-test", Stats())
    assert out.status == "quarantined"
    assert "deprecated" not in loaded.schema.predicates["status"].enum


def test_person_handles_merge_across_case_and_accents(loaded):
    keys = {r["canonical_key"] for r in loaded.conn.execute("SELECT canonical_key FROM entity WHERE class='Person'")}
    assert "@dave" in keys and "@Dave" not in keys                   # "dave" and "Dave" are one person
    assert "@josé-núñez" in keys                                     # non-ASCII names survive


def _first_chunk(eng):
    return eng.conn.execute("SELECT id, text FROM chunk LIMIT 1").fetchone()


def test_non_factual_candidates_are_routed_to_review_not_accepted(loaded):
    ch = _first_chunk(loaded)
    for modality in ("hypothetical", "counterfactual", "negated"):
        c = Candidate(Ref("Issue", key="#1"), "label", "x", quote=ch["text"][:20], chunk_id=ch["id"], modality=modality)
        out = loaded.commit(c, "R-test", Stats())
        assert out.status == "quarantined" and out.reason == f"non_factual:{modality}"


def test_self_reference_is_rejected_before_the_categorizer(loaded):
    ch = _first_chunk(loaded)
    c = Candidate(Ref("Decision", key="ADR-3"), "supersedes", Ref("Decision", key="ADR-3"),
                  quote=ch["text"][:20], chunk_id=ch["id"], origin="s1")
    assert loaded.commit(c, "R-test", Stats()).reason == "self_reference"


def test_models_yaml_binds_roles_and_rejects_bad_files(tmp_path, monkeypatch):
    from owler.config import Config
    from owler.roles import load_models
    m = load_models(DOMAIN.parents[1] / "models.yaml")
    assert set(m.roles) == {"s1_extractor", "embedder", "categorizer"}
    bad = tmp_path / "bad.yaml"
    bad.write_text("engines: {e: {kind: hash, dim: 8}}\nroles: {s1_extractor: e}\n")           # wrong kind for the role
    import pytest
    with pytest.raises(ValueError, match="needs kind"):
        load_models(bad)
    evil = tmp_path / "evil.yaml"
    evil.write_text("engines: {e: {kind: 'os.system', model: x}}\nroles: {}\n")                # no dotted import paths
    with pytest.raises(ValueError):
        load_models(evil)
    monkeypatch.setenv("OWLER_LLM_MODEL", "other-model")                                        # env beats the file
    assert Config().llm_model == "other-model"
