"""Audience views of a store (decision 86): what a customer-facing (or any restricted) consumer may see.

Levels are ordered `public` < `customer` < `internal`; a view at level L sees every element at L or below. Each
class, predicate and source kind has a `visibility` (else the schema's `default_visibility`, `internal` unless the
schema says otherwise) and optional `profiles` (audience names; empty means every profile).

A view is not a filter inside each tool: it is a separate in-memory database holding only the visible rows, built
once from the store file opened read-only. Every reader (search, entity, path, evidence, SPARQL, pack, ...) then runs
on it unchanged, so a tool cannot leak what is not there:

- source, chunk: source kinds the view may see;
- entity, alias: classes it may see, and only entities a visible fact names;
- assertion: accepted facts whose predicate, subject class and object class it may see and that keep at least one
  piece of evidence from a visible source; evidence: only those pieces;
- proposal, run, llm_cache: empty (review queues, run parameters and model answers are internal).

The schema is cut the same way, so `owler_schema` and the reflected `find_<class>` tools list only visible names.

A source's visibility covers its whole text: search snippets and `owler_evidence` sections show the text of a
visible source as it is. So a visible table whose `map:` also fills a hidden class or predicate still shows that
column in its rows; `warnings()` lists those cases (mark the source like its most private column, or split it).
"""

from __future__ import annotations

import duckdb

from .db import DB, DDL
from .schema import ANY, LITERALS, Schema
from .store import Store

LEVELS = {"public": 0, "customer": 1, "internal": 2}


def visible(item, schema: Schema, level: str, profile: str | None) -> bool:
    v = item.visibility or schema.default_visibility
    if LEVELS[v] > LEVELS[level]:
        return False
    return not (profile and item.profiles and profile not in item.profiles)


def cut_schema(schema: Schema, level: str, profile: str | None) -> Schema:
    """The schema as the view sees it: invisible classes, predicates and sources removed, and every domain/range
    list trimmed to visible classes (a predicate left with none is removed)."""
    classes = {c: d.model_copy(update={"parent": d.parent if d.parent and visible(schema.classes[d.parent], schema,
                                                                                    level, profile) else None})
               for c, d in schema.classes.items() if visible(d, schema, level, profile)}
    preds = {}
    for p, d in schema.predicates.items():
        if not visible(d, schema, level, profile):
            continue
        dom = [c for c in d.domains() if c in classes or c == ANY]
        rng = [r for r in d.ranges() if r in classes or r in LITERALS or r == ANY]
        if dom and rng:
            preds[p] = d.model_copy(update={"domain": dom, "range": rng})
    sources = {k: s for k, s in schema.sources.items() if visible(s, schema, level, profile)}
    return Schema.model_construct(version=schema.version, extends=schema.extends, classes=classes,
                                  predicates=preds, sources=sources, default_visibility=schema.default_visibility)


def warnings(schema: Schema, level: str, profile: str | None) -> list[str]:
    """Visible sources whose `map:` writes something this audience may not see (it stays readable in the rows)."""
    out = []
    for k, s in schema.sources.items():
        if not visible(s, schema, level, profile) or not s.map:
            continue
        hidden = set()
        for m in s.map:
            refs = [m.cls] + [f.cls for f in m.facts.values() if not isinstance(f, str)]
            hidden |= {c for c in refs if c in schema.classes and not visible(schema.classes[c], schema, level, profile)}
            hidden |= {p for p in m.facts if p in schema.predicates
                       and not visible(schema.predicates[p], schema, level, profile)}
        if hidden:
            out.append(f"source {k} is visible but its map fills {', '.join(sorted(hidden))}, which this audience "
                       "may not see: the facts are hidden, the row text is not")
    return out


def _in(names: list[str]) -> str:
    return "(" + ",".join("'" + n.replace("'", "''") + "'" for n in names) + ")" if names else "(NULL)"


def _selects(st: Store, sc: Schema):
    """The SELECT of each table of a view, over tables named with a prefix ("src." when attached)."""
    kinds, classes, preds = _in(list(sc.sources)), _in(list(sc.classes)), _in(list(sc.predicates))
    ns = st.cfg.namespace.replace("'", "''")

    def build(p: str) -> dict[str, str]:
        src = f"SELECT * FROM {p}source WHERE kind IN {kinds} AND namespace='{ns}'"
        cand = f"SELECT id FROM {p}entity WHERE class IN {classes} AND namespace='{ns}'"
        asr = (f"SELECT a.* FROM {p}assertion a WHERE a.status='accepted' AND a.namespace='{ns}' "
               f"AND a.predicate IN {preds} AND a.subject IN ({cand}) "
               f"AND (NOT a.object_is_entity OR a.object IN ({cand})) "
               f"AND EXISTS (SELECT 1 FROM {p}evidence v WHERE v.assertion_id=a.id AND v.source_id IN "
               f"(SELECT id FROM ({src})))")
        # an entity is shown only when a visible fact names it: one known only from an internal source stays hidden
        ent = (f"SELECT * FROM {p}entity WHERE id IN (SELECT subject FROM ({asr})) "
               f"OR id IN (SELECT object FROM ({asr}) WHERE object_is_entity)")
        return {"meta": f"SELECT * FROM {p}meta", "source": src,
                "chunk": f"SELECT * FROM {p}chunk WHERE source_id IN (SELECT id FROM ({src}))",
                "entity": ent, "alias": f"SELECT * FROM {p}alias WHERE entity_id IN (SELECT id FROM ({ent}))",
                "assertion": asr,
                "evidence": f"SELECT * FROM {p}evidence WHERE assertion_id IN (SELECT id FROM ({asr})) "
                            f"AND source_id IN (SELECT id FROM ({src}))",
                **{t: f"SELECT * FROM {p}{t} LIMIT 0" for t in ("run", "proposal", "llm_cache")}}
    return build


def view(st: Store, level: str, profile: str | None = None) -> Store:
    """A read-only Store over an in-memory copy of `st` that holds only what `level`/`profile` may see."""
    if level not in LEVELS:
        raise ValueError(f"visibility {level!r}: use one of {list(LEVELS)}")
    if profile is not None and not profile.strip():
        raise ValueError("profile must be a name")
    sc = cut_schema(st.schema, level, profile)
    q = _selects(st, sc)
    con = duckdb.connect(":memory:")
    try:                                    # fast path: the store file opened read-only next to this connection
        con.execute("ATTACH ? AS src (READ_ONLY)", [str(st.cfg.db_path)])
        for t, sql in q("src.").items():
            con.execute(f"CREATE TABLE {t} AS {sql}")
        con.execute("DETACH src")
    except duckdb.Error:                    # a writer in this process holds the file: copy rows over its connection
        con.close()
        con = duckdb.connect(":memory:")
        dim = int(st.conn.execute("SELECT value FROM meta WHERE key='embed_dim'").fetchone()["value"])
        con.execute(DDL.format(dim=dim))
        for t, sql in q("").items():
            res = st.conn.con.execute(sql)
            cols = [d[0] for d in res.description]
            rows = res.fetchall()
            if rows:
                con.executemany(f"INSERT INTO {t}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", rows)
    v = Store.__new__(Store)
    v.cfg, v.schema, v.embedder, v.read_only = st.cfg, sc, st.embedder, True
    v.conn, v.migrated, v.after_write = DB(con, True), None, None
    v.audience = {"visibility": level, "profile": profile, "warnings": warnings(st.schema, level, profile)}
    return v
