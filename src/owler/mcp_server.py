"""MCP server (stdio). Generic tools plus tools reflected from schema.yaml."""

from __future__ import annotations

import functools
import inspect
import threading
from pathlib import Path

from mcp.server.mcpserver import MCPServer as FastMCP
from mcp.server.mcpserver.exceptions import ToolError

from . import query
from .store import Store

_LOCK = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def inner(*a, **kw):
        with _LOCK:  # one DuckDB connection shared by tool threads
            return fn(*a, **kw)
    return inner


# Tools a restricted audience view does not get (decision 86): they report on the build (refusals, review queues,
# checks, competency questions written by the team), not on the knowledge the audience may read.
INTERNAL_TOOLS = {"owler_report", "owler_check_graph", "owler_contradictions", "owler_competency", "owler_proposals",
                  "owler_drift", "owler_locate"}


class _Current:
    """Stands in for the Store in workspace mode (decision 108): each tool call opens the ontology it names, read-only,
    and closes it afterwards, so the server never holds a store a writer needs."""

    def __init__(self):
        self.__dict__["store"] = None

    def __getattr__(self, k):
        st = self.__dict__["store"]
        if st is None:
            raise AttributeError(k)
        return getattr(st, k)


ONTOLOGY_HINT = " `ontology`: a name from owler_ontologies (may be left out when the workspace holds only one)."


def _pick(ontology: str | None, base: Path) -> str:
    from . import workspace as ws
    have = ws.names(base)
    if ontology:
        if ontology not in have:
            raise ToolError(f"no ontology {ontology!r} in the workspace {base}; available: {', '.join(have) or 'none'}")
        return ontology
    if len(have) == 1:
        return have[0]
    raise ToolError(f"name the ontology: one of {', '.join(have) or 'none (the workspace is empty)'}")


def _with_ontology(fn, cur: _Current, base: Path):
    """The same tool with one more argument, `ontology`; the named store is open while it runs."""
    sig = inspect.signature(fn, eval_str=True)

    def inner(*a, ontology: str | None = None, **kw):
        from . import workspace as ws
        from .config import Config
        name = _pick(ontology, base)
        try:
            st = Store(Config.load(ws.home_of(name, base)), read_only=True)
        except Exception as e:
            raise ToolError(f"cannot open ontology {name!r}: {type(e).__name__}: {e}") from e
        cur.__dict__["store"] = st
        try:
            return fn(*a, **kw)
        finally:
            cur.__dict__["store"] = None
            st.close()

    functools.update_wrapper(inner, fn)
    del inner.__wrapped__
    extra = inspect.Parameter("ontology", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None)
    inner.__signature__ = sig.replace(parameters=[*sig.parameters.values(), extra])
    return inner


def build_server(eng: Store | None, allow_review: bool = False, workspace: Path | None = None) -> FastMCP:
    """Serve one store, or with `workspace` every ontology in it: `owler_ontologies` lists them and each generic tool
    takes an `ontology` argument. Tools generated from a schema (`find_<class>`) need one store and are left out."""
    if workspace is not None:
        if allow_review:
            raise ValueError("review tools need one store: start the server with -w NAME or --home")
        eng = _Current()  # type: ignore[assignment]
    audience = getattr(eng, "audience", None) if workspace is None else None   # set by audience.view()
    if audience and allow_review:
        raise ValueError("an audience view is read-only: review tools cannot be served with --visibility/--profile")
    mcp = FastMCP("owler")
    _tool = mcp.tool

    def tool(**kw):
        def deco(fn):
            if audience and kw.get("name") in INTERNAL_TOOLS:
                return fn                                   # not registered for an audience view
            if workspace is not None:
                kw["description"] = kw.get("description", "") + ONTOLOGY_HINT
                return _tool(**kw)(_locked(_with_ontology(fn, eng, workspace)))
            return _tool(**kw)(_locked(fn))
        return deco

    mcp.tool = tool  # type: ignore[method-assign]

    @mcp.tool(name="owler_search", description="Hybrid search (alias, vector, full text). Returns entities and text hits.")
    def owler_search(text: str, cls: str | None = None, k: int = 5) -> dict:
        return query.search(eng, text, cls, k)

    @mcp.tool(name="owler_entity", description="Entity by id, key (e.g. #12, ADR-7) or name, with cited assertions. "
                                               "as_of is an ISO timestamp for time travel. `predicates` keeps only those "
                                               "verbs, `classes` only facts whose other end has those classes; "
                                               "depth 2-6 adds the neighbourhood within that many facts (same filters).")
    def owler_entity(ref: str, cls: str | None = None, as_of: str | None = None, predicates: list[str] | None = None,
                     classes: list[str] | None = None, depth: int = 1) -> dict:
        return query.entity_view(eng, ref, cls, as_of, predicates or None, classes or None, depth)

    @mcp.tool(name="owler_path", description="Shortest chain of facts between two entities (ids, keys or names), "
              "walking facts in both directions; a fact walked backwards shows its inverse name. Each step has its "
              "assertion id and quote. `predicates` limits the verbs walked; max_depth 1-6 (default 4).")
    def owler_path(source: str, target: str, max_depth: int = 4, predicates: list[str] | None = None,
                   as_of: str | None = None) -> dict:
        from . import graph
        return graph.path(eng, source, target, max_depth, predicates or None, as_of=as_of)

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

    @mcp.tool(name="owler_drift", description="Compare the store with each source's current state (the file, table "
              "or repository it was read from): facts whose quote is gone from the source, and new sections, rows or "
              "commits not ingested yet. Read-only; re-ingesting the source catches up.")
    def owler_drift(limit: int = 20) -> dict:
        from . import drift
        return drift.check(eng, None, limit)

    @mcp.tool(name="owler_locate", description="Where an entity lives: its tables (connection:table), repository "
              "paths (repo:path), pipelines, object-store paths and semantic-layer models, each checked against the "
              "database or git when check is true. Internal: not served to audience views.")
    def owler_locate(ref: str, cls: str | None = None, check: bool = True) -> dict:
        from . import locations
        return locations.locate(eng, ref, cls, check)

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
        st = query.stats(eng)
        if audience:
            st.pop("graph_check", None)                     # saved next to the full store: not the view's
            st["audience"] = audience
        return st

    if workspace is not None:
        from . import workspace as ws

        @_tool(name="owler_ontologies", description="Ontologies available in the Owler workspace: name, schema (id, "
               "name, version, classes with descriptions), counts of sources, entities and facts, last ingest, and "
               "state (ready, empty, or locked while a writer ingests). `text` keeps those mentioning it. Pass the "
               "name as `ontology` to the other tools.")
        def owler_ontologies(text: str | None = None) -> dict:
            return ws.listing(workspace, text)

        return mcp

    level = audience["visibility"] if audience else "internal"
    if audience and audience.get("profile"):
        level += f"/{audience['profile']}"

    @mcp.resource(f"owler://{eng.cfg.domain.name}/{level}", name="owler_pack", mime_type="text/markdown",
                  description="Context pack (decision 87): the most central entities with key facts and one quote "
                              "each, under a 30K-token budget, for what this server may show.")
    def owler_pack_resource() -> str:
        from . import pack
        with _LOCK:
            return pack.build(eng)["markdown"]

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
