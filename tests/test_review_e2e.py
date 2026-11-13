"""End-to-end: the review loop on a tiny store built inline (independent of the example dataset's contents)."""

import json
from pathlib import Path

from typer.testing import CliRunner

from owler import query, review
from owler.cli import app
from owler.config import Config
from owler.engine import Engine, Stats
from owler.models import Candidate, Ref

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"
ISSUES = [{"number": 1, "title": "Login fails", "state": "open", "user": "alice", "labels": [],
           "created_at": "2026-01-01T10:00:00Z", "body": "The Storage layer is not designed to be used for logins."}]


def test_review_loop_accept_reject_merge_and_hard_rules(tmp_path):
    cfg = Config(home=tmp_path / "h", domain=DOMAIN, embed_provider="hash", embed_dim=256)
    cfg.save()
    eng = Engine(cfg)
    eng.ingest_bytes(json.dumps(ISSUES).encode(), "issues.json", "github_issues")
    ch = eng.conn.execute("SELECT id, text FROM chunk LIMIT 1").fetchone()
    quote = "Login fails"
    def mk(**kw):
        return Candidate(chunk_id=ch["id"], quote=kw.pop("quote", quote), **kw)

    def commit(c):
        return eng.commit(c, "R-setup", Stats())

    # a judgement rejection (non-factual) -> can be accepted, and then it carries evidence and an audit trail
    negated = commit(mk(subject=Ref("Issue", key="#1"), predicate="label", object="login", modality="negated"))
    assert negated.reason == "non_factual:negated"
    # hard-rule rejection -> cannot be accepted, and a refused attempt must not add to the queue
    commit(mk(subject=Ref("Issue", key="#1"), predicate="label", object="x", quote="text that is nowhere"))
    commit(mk(subject=Ref("Issue", key="#1"), predicate="mentions", object="x"))           # -> unknown predicate + schema proposal
    pend = {p["kind"] + ":" + str(p.get("reason") or p.get("what")): p["id"] for p in query.proposals(eng, "pending")}
    assert {"quarantine:non_factual:negated", "quarantine:quote_not_in_source", "schema:predicate"} <= set(pend)

    n_before = len(query.proposals(eng, "pending", limit=1000))
    r = review.accept(eng, pend["quarantine:non_factual:negated"], "alice", "the text does state it")
    assert r["status"] == "accepted" and r["assertion"]
    ent = query.entity_view(eng, "#1")
    assert any(o["predicate"] == "label" and o["object"] == "login" and o["evidence"] for o in ent["outgoing"])
    assert query.verify(eng)["provenance_completeness"] == 1.0
    d = review.show(eng, pend["quarantine:non_factual:negated"])["decision"]
    assert d["by"] == "alice" and d["note"] and d["result"] == r["assertion"]

    try:
        review.accept(eng, pend["quarantine:quote_not_in_source"], "alice", "force it")
        raise AssertionError("a hard-rule rejection was accepted")
    except review.ReviewError as e:
        assert "hard rule" in str(e)
    assert len(query.proposals(eng, "pending", limit=1000)) == n_before - 1          # only the accepted one left the queue

    s = review.accept(eng, pend["schema:predicate"], "alice", "will add it")
    assert s["applied"] is False and "schema.yaml was NOT changed" in s["next"]
    assert "mentions" not in eng.schema.predicates

    # merge: two Component entities that are the same thing; their facts end up on one entity
    commit(mk(subject=Ref("Decision", key="ADR-1"), predicate="affects", object=Ref("Component", label="Storage layer")))
    commit(mk(subject=Ref("Decision", key="ADR-2"), predicate="affects", object=Ref("Component", label="Datastore")))
    comp = {r["label"]: r["id"] for r in eng.conn.execute("SELECT id, label FROM entity WHERE class='Component'")}
    pid = eng.propose("merge", {"new": comp["Datastore"], "near": comp["Storage layer"], "similarity": 0.9, "label": "Datastore"}, "R-setup")
    m = review.accept(eng, pid, "bob", "same component")
    assert m["merged"]["kept"] == comp["Storage layer"]
    rows = query.sparql(eng, 'SELECT ?k WHERE { ?d o:affects ?c ; o:key ?k . ?c rdfs:label "Storage layer" } ORDER BY ?k')["rows"]
    assert [r["k"] for r in rows] == ["ADR-1", "ADR-2"]
    assert not eng.conn.execute("SELECT 1 FROM entity WHERE label='Datastore'").fetchone()
    assert eng.resolver.resolve("Component", None, "Datastore").entity_id == comp["Storage layer"]    # old name still resolves
    assert query.verify(eng)["provenance_completeness"] == 1.0
    eng.close()

    # the same loop through the agent CLI, with a bulk dismissal that requires a reason
    run = CliRunner().invoke
    base = ["--home", str(cfg.home), "--domain", str(DOMAIN), "--json"]
    left = json.loads(run(app, base + ["review", "list"]).stdout)
    assert left and all(p["status"] == "pending" for p in left)
    assert run(app, base + ["review", "reject-all", "--kind", "quarantine"]).exit_code != 0         # --note is mandatory
    out = json.loads(run(app, base + ["review", "reject-all", "--kind", "quarantine", "--note", "not worth keeping", "--by", "carol"]).stdout)
    assert out["rejected"] >= 1
    assert run(app, base + ["review", "accept", "P-does-not-exist"]).exit_code == 1
    assert not [p for p in json.loads(run(app, base + ["review", "list", "--kind", "quarantine"]).stdout)]


def test_mcp_review_tools_exist_only_when_enabled(tmp_path):
    """In-process: the stdio transport is covered once, by test_e2e's MCP test."""
    import asyncio

    from owler.mcp_server import build_server

    cfg = Config(home=tmp_path / "h", domain=DOMAIN, embed_provider="hash", embed_dim=256)
    cfg.save()
    eng = Engine(cfg)
    eng.ingest_bytes(json.dumps(ISSUES).encode(), "issues.json", "github_issues")
    ch = eng.conn.execute("SELECT id FROM chunk LIMIT 1").fetchone()
    eng.commit(Candidate(Ref("Issue", key="#1"), "label", "x", quote="Login fails", chunk_id=ch["id"], modality="negated"),
               "R", Stats())
    pid = query.proposals(eng, "pending")[0]["id"]
    aid = eng.conn.execute("SELECT id FROM assertion WHERE predicate='title' LIMIT 1").fetchone()["id"]

    def tools(server):
        return {t.name for t in asyncio.run(server.list_tools())}

    def call(server, name, args):
        res = asyncio.run(server.call_tool(name, args))
        assert not res.is_error, res
        return json.loads(res.content[0].text)

    read_only = build_server(eng)
    assert not [t for t in tools(read_only) if t.startswith("owler_review")]          # default: read-only
    ev = call(read_only, "owler_evidence", {"assertion_id": aid, "context_chars": 80})["evidence"][0]
    assert ev["verified"] and "Login fails" in ev["context"] and len(ev["context"]) > len(ev["quote"])
    reviewer = build_server(eng, allow_review=True)
    assert {"owler_review_show", "owler_review_accept", "owler_review_reject"} <= tools(reviewer)
    assert call(reviewer, "owler_review_reject", {"proposal_id": pid, "note": "agent says no"})["status"] == "rejected"
    eng.close()
