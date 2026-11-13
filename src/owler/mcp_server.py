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
        with _LOCK:  # one DuckDB connection shared by tool threads
            return fn(*a, **kw)
    return inner


def build_server(eng: Engine, allow_review: bool = False) -> FastMCP:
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

    @mcp.tool(name="owler_evidence", description="Evidence for one assertion, re-verified against the stored source. "
              "Set context_chars (for example 600) to also get the surrounding source text of each verified quote, "
              "which is where the rationale for a fact usually is. scope='section' returns the whole markdown section "
              "of each quote; scope='document' returns every section of the source (alternatives, consequences), "
              "all re-verified.")
    def owler_evidence(assertion_id: str, context_chars: int = 0, scope: str = "quote") -> dict:
        return query.evidence(eng, assertion_id, context_chars, scope)

    @mcp.tool(name="owler_lineage", description="Whole replacement chain of an entity (default predicate "
              "'supersedes', e.g. ADR-10 -> ADR-7 -> ADR-3), newest first, in one call: each node's title, status, "
              "what it replaces and what replaced it, plus the verified text of its defining document "
              "(with_text). Use it for 'what did we choose and why' questions.")
    def owler_lineage(ref: str, predicate: str = "supersedes", with_text: bool = True,
                      as_of: str | None = None) -> dict:
        return query.lineage(eng, ref, predicate, with_text, as_of)

    @mcp.tool(name="owler_report", description="Ingestion report: model-extracted (S1) facts that were accepted, with "
                                                "quote and file; refused candidates grouped by reason with examples; "
                                                "hints on schema fit, paraphrased quotes, invented identifiers, low yield. "
                                                "`source` filters by URI substring. Read-only.")
    def owler_report(source: list[str] | None = None, examples: int = 5) -> dict:
        from . import report as rep
        return rep.build(eng, examples, source or None)

    @mcp.tool(name="owler_check_graph", description="Full-graph SHACL check of the accepted store: one-value "
                                                    "predicates with two values (conflict), missing required predicates, "
                                                    "domain/range breaks. Read-only; reports, never fixes.")
    def owler_check_graph(limit: int = 100) -> dict:
        return query.graph_check(eng, limit)

    @mcp.tool(name="owler_contradictions", description="Facts another document explicitly denies, facts stated only "
                                                       "by a document a newer one replaces (with what the newer one "
                                                       "says), and one-value predicates with two values. Each with "
                                                       "its quotes. Read-only; a reviewer decides.")
    def owler_contradictions(limit: int = 50) -> dict:
        from . import contradictions
        return contradictions.find(eng, limit)

    @mcp.tool(name="owler_sparql", description="Read-only SPARQL over the accepted graph. Prefixes o:, rdf:, rdfs:, xsd:, prov:, "
                                               "dcterms:, schema: are bound. Entities have o:key (= dcterms:identifier) "
                                               "and rdfs:label. Each fact is also an rdf:Statement / prov:Entity that "
                                               "prov:wasDerivedFrom evidence; evidence has prov:value (the quote) and "
                                               "prov:wasQuotedFrom a source with dcterms:source (its URI).")
    def owler_sparql(query_text: str, as_of: str | None = None, limit: int = 100) -> dict:
        return query.sparql(eng, query_text, as_of, limit)

    @mcp.tool(name="owler_competency", description="Run the competency questions; returns coverage and failures.")
    def owler_competency() -> dict:
        return query.run_cqs(eng)

    @mcp.tool(name="owler_proposals", description="Pending quarantine/merge/schema proposals for review.")
    def owler_proposals(kind: str | None = None, limit: int = 50) -> list[dict]:
        return query.proposals(eng, "pending", kind, limit)

    if allow_review:
        from . import review

        def _guard(fn):
            try:
                return fn()
            except review.ReviewError as e:
                return {"error": str(e)}

        @mcp.tool(name="owler_review_show", description="One proposal with its source context (quote and surrounding text).")
        def owler_review_show(proposal_id: str) -> dict:
            return _guard(lambda: review.show(eng, proposal_id))

        @mcp.tool(name="owler_review_accept", description="Accept a proposal. Quarantined facts are re-committed through the "
                  "full gate (quote and shapes must still pass); merges join two entities; schema proposals only acknowledge "
                  "(schema.yaml is not edited). Give a reason in `note`.")
        def owler_review_accept(proposal_id: str, note: str, reviewer: str = "mcp-agent") -> dict:
            return _guard(lambda: review.accept(eng, proposal_id, reviewer, note))

        @mcp.tool(name="owler_review_reject", description="Reject (dismiss) a proposal. Give a reason in `note`.")
        def owler_review_reject(proposal_id: str, note: str, reviewer: str = "mcp-agent") -> dict:
            return _guard(lambda: review.reject(eng, proposal_id, reviewer, note))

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
