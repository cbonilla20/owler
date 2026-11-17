"""A compact context pack for agents (decision 87): the most central entities with their key facts and one quote
each, under a token budget, as markdown (what an agent loads) and JSON-LD (the same selection, for tools).

Ranking: PageRank over the live entity-to-entity facts (both directions, 30 iterations), ties broken by the number
of facts and then by name. Entities are added in rank order with their facts (literals first, then links, each with
its shortest quote and source) until the next block would pass the budget; an entity that does not fit is skipped
and smaller ones after it may still fit. Tokens are estimated as characters / 4 (no tokenizer is loaded); the
markdown stays under the budget by that estimate, which runs high for English prose.

Run it on an audience view (decision 86) to get a pack for that audience: the view holds only what it may see.
"""

from __future__ import annotations

from collections import defaultdict

from . import __version__
from .query import LIVE
from .schema import O
from .store import Store

CHARS_PER_TOKEN = 4
QUOTE_MAX = 180
DEFAULT_TOKENS = 30000


def tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def _rank(nodes: set[str], edges: list[tuple[str, str]], iters: int = 30, d: float = 0.85) -> dict[str, float]:
    nbr = defaultdict(set)
    for a, b in edges:
        if a != b:
            nbr[a].add(b)
            nbr[b].add(a)
    n = len(nodes) or 1
    pr = dict.fromkeys(nodes, 1 / n)
    for _ in range(iters):
        nxt = dict.fromkeys(nodes, (1 - d) / n)
        sink = sum(pr[x] for x in nodes if not nbr[x])
        for x in nodes:
            if nbr[x]:
                share = d * pr[x] / len(nbr[x])
                for y in nbr[x]:
                    nxt[y] += share
        for x in nodes:
            nxt[x] += d * sink / n
        pr = nxt
    return pr


def _short(q: str) -> str:
    q = " ".join(q.split())
    return q if len(q) <= QUOTE_MAX else q[:QUOTE_MAX - 1].rstrip() + "…"


def build(st: Store, max_tokens: int = DEFAULT_TOKENS) -> dict:
    ns = st.cfg.namespace
    ents = {r["id"]: dict(r) for r in st.conn.execute(
        "SELECT id, class, canonical_key, label FROM entity WHERE namespace=?", (ns,)).fetchall()}
    facts = [dict(r) for r in st.conn.execute(
        f"SELECT a.id, a.subject, a.predicate, a.object, a.object_is_entity FROM assertion a "
        f"WHERE a.namespace=$ns AND {LIVE} ORDER BY a.id", {"t": None, "ns": ns}).fetchall()]
    quotes: dict[str, tuple[str, str]] = {}
    for r in st.conn.execute("SELECT v.assertion_id, v.quote, s.uri FROM evidence v JOIN source s ON s.id=v.source_id "
                             "ORDER BY length(v.quote), v.id").fetchall():
        quotes.setdefault(r["assertion_id"], (_short(r["quote"]), r["uri"]))
    facts = [f for f in facts if f["id"] in quotes and f["subject"] in ents
             and (not f["object_is_entity"] or f["object"] in ents)]
    by_subject = defaultdict(list)
    for f in facts:
        by_subject[f["subject"]].append(f)
    linked = [(f["subject"], f["object"]) for f in facts if f["object_is_entity"]]
    pr = _rank(set(ents), linked)
    degree = defaultdict(int)
    for f in facts:
        degree[f["subject"]] += 1
        if f["object_is_entity"]:
            degree[f["object"]] += 1

    def name(eid: str) -> str:
        e = ents[eid]
        return e["canonical_key"] if e["canonical_key"] and e["canonical_key"] != e["label"] else e["label"]

    order = sorted((e for e in ents if by_subject[e]),
                   key=lambda e: (-pr[e], -degree[e], name(e).lower()))
    head = (f"# Owler context pack: {st.cfg.domain.name}\n\n"
            f"Schema {st.schema.version}, owler {__version__}"
            + (f", audience {st.audience['visibility']}" + (f"/{st.audience['profile']}" if st.audience["profile"]
                                                           else "") if getattr(st, "audience", None) else "")
            + ". Entities by centrality; each fact cites one verbatim quote and its source. Ask the Owler MCP tools "
              "(owler_entity, owler_evidence) for everything else.\n")
    budget = max_tokens * CHARS_PER_TOKEN
    used = len(head)
    blocks, graph, kept_facts, skipped = [], [], 0, 0
    for eid in order:
        e = ents[eid]
        fs = sorted(by_subject[eid], key=lambda f: (f["object_is_entity"], f["predicate"], str(f["object"])))
        title = e["label"] + (f" ({e['class']}, {e['canonical_key']})" if e["canonical_key"] and
                              e["canonical_key"] != e["label"] else f" ({e['class']})")
        lines = [f"\n## {title}\n"]
        node = {"@id": f"urn:owler:e:{eid}", "@type": f"o:{e['class']}", "rdfs:label": e["label"],
                **({"o:key": e["canonical_key"]} if e["canonical_key"] else {}), "o:facts": []}
        for f in fs:
            obj = name(f["object"]) if f["object_is_entity"] else f["object"]
            q, src = quotes[f["id"]]
            lines.append(f"- {f['predicate']}: {obj} — “{q}” ({src})\n")
            node["o:facts"].append({"o:predicate": f"o:{f['predicate']}",
                                    "o:object": ({"@id": f"urn:owler:e:{f['object']}"} if f["object_is_entity"]
                                                 else f["object"]),
                                    "prov:value": q, "dcterms:source": src, "o:assertion": f["id"]})
        block = "".join(lines)
        if used + len(block) > budget:
            skipped += 1
            continue
        used += len(block)
        blocks.append(block)
        graph.append(node)
        kept_facts += len(fs)
    md = head + "".join(blocks)
    jsonld = {"@context": {"o": str(O), "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
                           "prov": "http://www.w3.org/ns/prov#", "dcterms": "http://purl.org/dc/terms/"},
              "@graph": graph}
    return {"markdown": md, "jsonld": jsonld, "tokens": tokens(md), "max_tokens": max_tokens,
            "entities": len(graph), "entities_total": len(order), "facts": kept_facts, "facts_total": len(facts),
            "skipped": skipped}
