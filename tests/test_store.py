"""Roadmap step 14: readers open a `Store`, never the write engine, so they run no domain code."""

import ast
import asyncio
import json
import shutil
from pathlib import Path

import pytest

from owler import contradictions, dashboard, query
from owler.config import Config
from owler.engine import Engine
from owler.mcp_server import build_server
from owler.store import Store

from conftest import DOMAIN

READERS = ["store", "evidence", "query", "report", "evaluate", "contradictions", "dashboard", "mcp_server"]


def test_read_modules_do_not_import_the_engine():
    src = Path(__file__).resolve().parents[1] / "src" / "owler"
    for name in READERS:
        tree = ast.parse((src / f"{name}.py").read_text())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert "engine" not in mods, f"{name}.py imports the write engine"


@pytest.fixture
def exploding_domain(tmp_path) -> Path:
    """The golden domain with a mappers.py that raises on import."""
    dom = tmp_path / "domain"
    shutil.copytree(DOMAIN, dom, ignore=shutil.ignore_patterns("data", "s1_cache.jsonl", "__pycache__", "experiments"))
    (dom / "mappers.py").write_text("raise RuntimeError('domain code ran in a read path')\n")
    return dom


def test_readers_and_mcp_run_without_domain_code(golden_copy, exploding_domain):
    cfg = Config.load(golden_copy, exploding_domain)
    with pytest.raises(RuntimeError, match="domain code ran"):
        Engine(cfg, decision=False)                                   # the write path does load it

    st = Store(cfg, read_only=True)
    try:
        assert query.verify(st)["provenance_completeness"] == 1.0
        found = contradictions.find(st)
        assert found["by_kind"].get("superseded_source") and "warning" not in found
        d = dashboard.build(st, checks=False)
        assert d["facts"] and d["provenance"]["completeness"] == 1.0
        server = build_server(st)
        res = asyncio.run(server.call_tool("owler_contradictions", {}))
        assert not res.is_error and json.loads(res.content[0].text)["contradictions"] == found["contradictions"]
    finally:
        st.close()


def test_document_entities_recorded_at_ingest_and_backfilled_for_older_stores(golden_copy):
    st = Store(Config.load(golden_copy, DOMAIN), read_only=True)
    before = contradictions.find(st)
    st.close()
    eng = Engine(Config.load(golden_copy, DOMAIN), decision=False)
    eng.conn.execute("UPDATE source SET doc_entity=NULL")              # a store from before the column
    eng.close()
    st = Store(Config.load(golden_copy, DOMAIN), read_only=True)
    old = contradictions.find(st)
    st.close()
    assert "warning" in old and not old["by_kind"].get("superseded_source")
    Engine(Config.load(golden_copy, DOMAIN), decision=False).close()   # any writer fills them in
    st = Store(Config.load(golden_copy, DOMAIN), read_only=True)
    assert contradictions.find(st) == before
    st.close()


def test_mcp_review_decisions_run_the_post_write_hook(golden_copy):
    eng = Engine(Config.load(golden_copy, DOMAIN), decision=False)
    calls = []
    eng.after_write = calls.append
    pid = query.proposals(eng, "pending")[0]["id"]
    server = build_server(eng, allow_review=True)
    asyncio.run(server.call_tool("owler_review_reject", {"proposal_id": pid, "note": "t"}))
    asyncio.run(server.call_tool("owler_review_reject", {"proposal_id": pid, "note": "again"}))   # refused: already rejected
    eng.close()
    assert calls == [eng]
