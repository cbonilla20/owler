"""MCP server (stdio). Generic tools plus tools reflected from schema.yaml."""

from __future__ import annotations

import functools
import threading

from mcp.server.mcpserver import MCPServer as FastMCP

from . import query
from .engine import Engine

_LOCK = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def inner(*a, **kw):
        with _LOCK:  # one SQLite connection shared by tool threads
            return fn(*a, **kw)
    return inner


def build_server(eng: Engine) -> FastMCP:
    mcp = FastMCP("owler")
    _tool = mcp.tool

    def tool(**kw):
        def deco(fn):
            return _tool(**kw)(_locked(fn))
        return deco

    mcp.tool = tool  # type: ignore[method-assign]

    @mcp.tool(name="owler_search", description="Hybrid search (alias, vector, full text). Returns entities and text hits.")
    def owler_search(text: str, cls: str | None = None, k: int = 5) -> dict:
        return query.search(eng, text, cls, k)

    @mcp.tool(name="owler_entity", description="Entity by id, key (e.g. #12, ADR-7) or name, with cited assertions. "
                                               "as_of is an ISO timestamp for time travel.")
    def owler_entity(ref: str, cls: str | None = None, as_of: str | None = None) -> dict:
        return query.entity_view(eng, ref, cls, as_of)

    @mcp.tool(name="owler_evidence", description="Evidence for one assertion, re-verified against the stored source.")
    def owler_evidence(assertion_id: str) -> dict:
        return query.evidence(eng, assertion_id)

    @mcp.tool(name="owler_sparql", description="Read-only SPARQL over the accepted graph. Prefix o: is bound; "
                                               "entities have o:key and rdfs:label.")
    def owler_sparql(query_text: str, as_of: str | None = None, limit: int = 100) -> dict:
        return query.sparql(eng, query_text, as_of, limit)

    @mcp.tool(name="owler_competency", description="Run the competency questions; returns coverage and failures.")
    def owler_competency() -> dict:
        return query.run_cqs(eng)

    @mcp.tool(name="owler_proposals", description="Pending quarantine/merge/schema proposals for review.")
    def owler_proposals(kind: str | None = None, limit: int = 50) -> list[dict]:
        return query.proposals(eng, "pending", kind, limit)

    @mcp.tool(name="owler_schema", description="Classes and predicates of the domain schema.")
    def owler_schema() -> dict:
        return eng.schema.model_dump()

    @mcp.tool(name="owler_stats", description="Counts of sources, entities, assertions and pending proposals.")
    def owler_stats() -> dict:
        return query.stats(eng)

    def reflect(cname: str, desc: str) -> None:
        def find(text: str, k: int = 5) -> dict:
            return query.search(eng, text, cname, k)

        def get(ref: str, as_of: str | None = None) -> dict:
            return query.entity_view(eng, ref, cname, as_of)

        mcp.add_tool(_locked(find), name=f"find_{cname.lower()}", description=f"Search {cname} entities. {desc}")
        mcp.add_tool(_locked(get), name=f"get_{cname.lower()}", description=f"Get one {cname} (id, key or name) with cited assertions.")

    for cname, cdef in eng.schema.classes.items():
        reflect(cname, cdef.description)
    return mcp
