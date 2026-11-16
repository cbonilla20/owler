"""Audience views (decision 86): a customer-facing MCP server shows no internal fact, quote, source or name. Offline."""

import asyncio
from pathlib import Path

import pytest

from owler import audience
from owler.config import Config
from owler.engine import Engine
from owler.mcp_server import build_server
from owler.store import Store

OPS = Path(__file__).resolve().parents[1] / "examples" / "operations-mini"
# the operations reference, marked up: runbooks and systems are for customers, roles and rules stay internal;
# capabilities only for the "sales" profile
MARKS = {"classes": {"Process": "customer", "Step": "customer", "System": "customer", "Component": "customer",
                     "Capability": "customer", "Role": "customer"},
         "predicates": {"stepOf": "customer", "position": "customer", "precedes": "customer", "partOf": "customer",
                        "exposes": "customer", "runsIn": "customer", "performs": "customer"},
         "sources": {"runbooks": "customer", "systems": "customer"}}
INTERNAL = ["No manual production patches", "Two-person release", "hand patch", "file:roles.csv", "file:rules.csv",
            "Release manager", "On-call engineer", "Finance analyst", "can_modify", "Rule"]


@pytest.fixture(scope="module")
def ops_store(tmp_path_factory):
    import yaml
    base = tmp_path_factory.mktemp("aud")
    dom = base / "dom"
    dom.mkdir()
    from owler.schema import CORE_DIR
    sc = yaml.safe_load((OPS / "schema.yaml").read_text())
    packs = [yaml.safe_load((CORE_DIR / f"{n}.yaml").read_text()) for n in ("operations", "core")]
    for part, marks in MARKS.items():
        for name, vis in marks.items():
            if part == "sources":
                sc["sources"][name]["visibility"] = vis
            else:   # a domain entry replaces the pack's whole definition, so copy it before marking it
                full = next(p[part][name] for p in packs if name in p[part])
                sc[part][name] = {**full, "visibility": vis}
    sc["classes"]["Capability"]["profiles"] = ["sales"]
    (dom / "schema.yaml").write_text(yaml.safe_dump(sc, sort_keys=False))
    cfg = Config.load(base / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    for kind in ("runbooks", "roles", "rules", "systems"):
        eng.ingest_file(next((OPS / "data").glob(f"{kind}.*")), kind)
    eng.close()
    return cfg


def _call(server, name, args):
    res = asyncio.run(server.call_tool(name, args))
    return "\n".join(c.text for c in res.content)


def test_customer_view_leaks_nothing_through_any_tool(ops_store):
    st = Store(ops_store, read_only=True)
    full = build_server(st)
    assert "Two-person release" in _call(full, "owler_search", {"text": "Two-person release"})   # it is in the store
    v = audience.view(st, "customer", "support")
    server = build_server(v)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert not names & {"owler_report", "owler_proposals", "owler_check_graph", "owler_contradictions",
                        "owler_competency", "find_rule", "find_capability"}
    assert {"owler_search", "owler_entity", "owler_path", "owler_sparql", "find_process"} <= names
    out = [_call(server, "owler_schema", {}), _call(server, "owler_stats", {})]
    for q in ("Two-person release", "release", "Release manager", "Finance analyst", "Invoice export", "rules"):
        out.append(_call(server, "owler_search", {"text": q, "k": 20}))
    for ref in ("Release a version", "Ledger platform", "Release pipeline", "Handle a production incident"):
        out.append(_call(server, "owler_entity", {"ref": ref, "depth": 3}))
    out.append(_call(server, "owler_path", {"source": "Release a version", "target": "Ledger platform"}))
    out.append(_call(server, "owler_sparql", {"query_text": "SELECT ?s ?p ?o WHERE { ?s ?p ?o }", "limit": 5000}))
    for row in v.conn.execute("SELECT id FROM assertion").fetchall():
        out.append(_call(server, "owler_evidence", {"assertion_id": row["id"], "scope": "document"}))
    blob = "\n".join(ln for ln in "\n".join(out).splitlines() if '"query":' not in ln)   # search echoes its input
    assert "Freeze the main branch" in blob and "Ledger platform" in blob             # the view is not empty
    for word in INTERNAL:
        assert word not in blob, word
    support = _call(server, "owler_entity", {"ref": "Ledger platform", "depth": 2})
    assert "exposes" not in support and "Capability" not in support                  # capabilities: sales only
    assert any("systems" in w and "Capability" in w for w in v.audience["warnings"])  # ... but systems' rows show them
    sales = audience.view(st, "customer", "sales")
    assert "Invoice export" in _call(build_server(sales), "owler_entity", {"ref": "Ledger platform"})
    with pytest.raises(ValueError, match="read-only"):
        build_server(v, allow_review=True)
    st.close()


def test_view_levels_and_defaults(ops_store):
    st = Store(ops_store, read_only=True)
    pub = audience.view(st, "public")
    assert pub.conn.execute("SELECT count(*) n FROM assertion").fetchone()["n"] == 0   # nothing is marked public
    internal = audience.view(st, "internal")
    n = st.conn.execute("SELECT count(*) n FROM assertion WHERE status='accepted'").fetchone()["n"]
    assert internal.conn.execute("SELECT count(*) n FROM assertion").fetchone()["n"] == n
    with pytest.raises(ValueError):
        audience.view(st, "secret")
    st.close()
