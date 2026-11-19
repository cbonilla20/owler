"""Draft an Owler `map:` from an Apache Ossie semantic model (decision 93).

Ossie (incubating, spec 0.3.0.dev0) describes a warehouse's datasets, their fields, keys and the joins between them.
That is the catalog a `map:` needs, so a warehouse that already has an Ossie model need not be mapped by hand:

- dataset -> class (description; `ai_context` synonyms as `aliases`), `primary_key` (one field) -> a key template
  `<dataset>/{field}` and a `key_pattern`;
- relationship (`from` is the many side, single-column joins) -> a link predicate with `functional: true` and the
  `to` dataset's key template filled from the `from` column;
- field -> a literal predicate (`date` for Date/DateTime types), its description and synonyms (as `aliases`);
- dataset -> a `format: sql` source whose query selects the fields (a field's `expression.sql` becomes
  `<expr> AS <name>` unless it is the plain column) from the dataset's `source`.

Metrics are not imported: Owler keeps knowledge, not figures (they stay in the semantic layer; link them with
`locatedInSemanticModel`, decision 92). The draft is written for review and never applied.
"""

from __future__ import annotations

import re

import yaml

SPEC = "0.3"
_IDENT = re.compile(r"^[A-Za-z_][\w$]*$")
_TABLE = re.compile(r"^[A-Za-z_][\w$]*(\.[A-Za-z_][\w$]*){0,2}$")
DATE_TYPES = {"Date", "DateTime", "DateTimeTz"}


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])", name) if w]


def class_name(name: str) -> str:
    ws = _words(name)
    base = "".join(w[:1].upper() + w[1:] for w in ws) or "Thing"
    if base.endswith("ies") and len(base) > 4:
        return base[:-3] + "y"
    if base.endswith("s") and not base.endswith("ss") and len(base) > 3:
        return base[:-1]
    return base


def pred_name(name: str) -> str:
    ws = _words(name)
    return (ws[0].lower() + "".join(w[:1].upper() + w[1:] for w in ws[1:])) if ws else "value"


def _synonyms(ai) -> list[str]:
    return [str(s) for s in (ai.get("synonyms") or [])] if isinstance(ai, dict) else []


def _desc(obj: dict, extra: str = "") -> str:
    d = (obj.get("description") or obj.get("label") or "").strip()
    return " ".join(p for p in (d, extra) if p)


def _aliases(obj: dict) -> dict:
    """`ai_context` synonyms as the element's aliases (decision 105), so S1 sees them as other names."""
    syn = _synonyms(obj.get("ai_context"))
    return {"aliases": syn} if syn else {}


def _expr(field: dict) -> str | None:
    e = field.get("expression") or {}
    if isinstance(e, str):
        return e
    if e.get("sql"):
        return str(e["sql"]).strip()
    for d in e.get("dialects") or []:
        if d.get("expression"):
            return str(d["expression"]).strip()
    return None


def draft(model: dict) -> tuple[dict, list[str]]:
    """(schema fragment with classes, predicates and sources, notes about what was skipped)."""
    notes: list[str] = []
    ver = str(model.get("version", ""))
    if not ver.startswith(SPEC):
        notes.append(f"model version {ver!r}: written for Ossie {SPEC}.x; check the draft closely")
    datasets = {d["name"]: d for d in model.get("datasets") or [] if isinstance(d, dict) and d.get("name")}
    classes, preds, sources = {}, {}, {}
    keys: dict[str, tuple[str, str]] = {}           # dataset -> (key field, key template prefix)
    for name, d in datasets.items():
        cls = class_name(name)
        pk = d.get("primary_key") or []
        cdef = {"description": _desc(d) or f"A row of the {name} dataset.", **_aliases(d)}
        if len(pk) == 1:
            keys[name] = (pk[0], f"{name}/")
            cdef |= {"key_pattern": re.escape(f"{name}/") + ".+", "key_case": "keep", "merge": {"embedding": False}}
        else:
            notes.append(f"dataset {name}: " + ("no primary_key" if not pk else f"composite primary_key {pk}")
                         + ": rows become unkeyed entities named by their first field; set a key by hand")
        classes[cls] = cdef
    links: dict[str, list[tuple[str, str, str]]] = {}   # from dataset -> [(predicate, to dataset, from column)]
    for r in model.get("relationships") or []:
        fr, to, fc, tc = r.get("from"), r.get("to"), r.get("from_columns") or [], r.get("to_columns") or []
        if fr not in datasets or to not in datasets:
            notes.append(f"relationship {r.get('name')}: unknown dataset")
            continue
        if len(fc) != 1 or to not in keys or tc != [keys[to][0]]:
            notes.append(f"relationship {r.get('name')}: only single-column joins to the other dataset's primary "
                         "key become links; skipped")
            continue
        p = pred_name(r.get("name") or f"{fr}_{to}")
        preds[p] = {"description": _desc(r, f"The {class_name(fr)} refers to this {class_name(to)} "
                                            f"({fr}.{fc[0]} = {to}.{tc[0]}).").strip(),
                    "domain": class_name(fr), "range": class_name(to), "functional": True, **_aliases(r)}
        links.setdefault(fr, []).append((p, to, fc[0]))
    for name, d in datasets.items():
        cls = class_name(name)
        cols, facts = [], {}
        key_field = keys.get(name, (None,))[0]
        link_cols = {c for _, _, c in links.get(name, [])}
        for f in d.get("fields") or []:
            fname, expr = f.get("name"), _expr(f)
            if not fname or not _IDENT.match(fname):
                notes.append(f"dataset {name}: field {fname!r} has no plain name; skipped")
                continue
            if expr is None:
                notes.append(f"dataset {name}: field {fname} has no expression; skipped")
                continue
            cols.append(fname if expr == fname else f"{expr} AS {fname}")
            if fname == key_field or fname in link_cols:
                continue
            p = pred_name(fname)
            rng = "date" if f.get("datatype") in DATE_TYPES else "string"
            if p in preds and preds[p].get("range") != rng:
                p = pred_name(f"{name}_{fname}")
            entry = preds.setdefault(p, {"description": _desc(f) or f"The {fname} of the row.", **_aliases(f),
                                         "domain": [], "range": rng})
            if cls not in entry["domain"]:
                entry["domain"].append(cls)
            facts[p] = "{" + fname + "}"
        for p, to, col in links.get(name, []):
            facts[p] = {"class": class_name(to), "key": keys[to][1] + "{" + col + "}"}
            if col not in [c.split(" AS ")[-1] for c in cols]:
                cols.append(col)
        if key_field and key_field not in [c.split(" AS ")[-1] for c in cols]:
            cols.insert(0, key_field)
        if not cols:
            notes.append(f"dataset {name}: no usable fields; no source drafted")
            continue
        src = str(d.get("source") or "").strip()
        frm = src if _TABLE.match(src) else f"({src}) AS {name}"
        row = {"class": cls}
        if key_field:
            row["key"] = keys[name][1] + "{" + key_field + "}"
        else:
            row["label"] = "{" + cols[0].split(" AS ")[-1] + "}"
        row["facts"] = facts
        sources[name] = {"format": "sql", "query": f"SELECT {', '.join(cols)} FROM {frm}", "map": [row]}
    for p in preds.values():
        if isinstance(p.get("domain"), list) and len(p["domain"]) == 1:
            p["domain"] = p["domain"][0]
    n_metrics = len(model.get("metrics") or []) + sum(len(d.get("metrics") or []) for d in datasets.values())
    if n_metrics:
        notes.append(f"{n_metrics} metrics not imported: figures stay in the semantic layer "
                     "(link them with locatedInSemanticModel)")
    return {"classes": classes, "predicates": preds, "sources": sources}, notes


def draft_yaml(model: dict, origin: str) -> tuple[str, list[str]]:
    frag, notes = draft(model)
    head = (f"# DRAFT from {model.get('name', '?')} ({origin}), as an Ossie {model.get('version', '?')} model.\n"
            "# Review it, then copy what fits into schema.yaml (extends: [core]); `owler ingest-db CONNECTION` reads\n"
            "# each `format: sql` source. Nothing here was applied.\n"
            + "".join(f"# note: {n}\n" for n in notes))
    return head + yaml.safe_dump(frag, sort_keys=False, allow_unicode=True, width=120), notes


_TYPES = {"date": "Date", "timestamp": "DateTime", "datetime": "DateTime", "timestamptz": "DateTimeTz",
          "timestamp with time zone": "DateTimeTz"}


def from_catalog(conn, tables: list[str] | None = None) -> dict:
    """An Ossie-shaped model read from a database's catalog (roadmap step 21): tables, columns, primary keys and
    foreign keys, so `draft` maps a database the way it maps a semantic model. SQLite and DuckDB connections."""
    from . import connections
    if conn.kind == "sqlite":
        names = [r["name"] for r in connections.fetch(
            conn, "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' "
                  "ORDER BY name")]
        cols = lambda t: [(r["name"], r["type"], r["pk"]) for r in
                          connections.fetch(conn, f"PRAGMA table_info('{t}')")]
        fks = lambda t: [(r["from"], r["table"], r["to"]) for r in
                         connections.fetch(conn, f"PRAGMA foreign_key_list('{t}')")]
    elif conn.kind == "duckdb":
        names = [r["table_name"] for r in connections.fetch(
            conn, "SELECT table_name FROM information_schema.tables WHERE table_schema='main' ORDER BY table_name")]

        def cols(t):
            pk = {c for r in connections.fetch(conn, "SELECT constraint_column_names c FROM duckdb_constraints() "
                                                     f"WHERE table_name='{t}' AND constraint_type='PRIMARY KEY'")
                  for c in r["c"]}
            return [(r["column_name"], r["data_type"], int(r["column_name"] in pk)) for r in connections.fetch(
                conn, f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name='{t}' "
                      "ORDER BY ordinal_position")]

        def fks(t):
            out = []
            for r in connections.fetch(conn, "SELECT constraint_column_names c, referenced_table r, "
                                             "referenced_column_names rc FROM duckdb_constraints() WHERE "
                                             f"table_name='{t}' AND constraint_type='FOREIGN KEY'"):
                out += [(a, r["r"], b) for a, b in zip(r["c"], r["rc"])]
            return out
    else:
        raise ValueError(f"reading the catalog of a {conn.kind} connection is not supported yet (sqlite, duckdb)")
    pick = [n for n in names if not tables or n in tables]
    datasets, rels = [], []
    for t in pick:
        if not _IDENT.match(t):
            continue
        cs = cols(t)
        pk = [c for c, _, k in sorted(cs, key=lambda x: x[2]) if k]
        datasets.append({"name": t, "source": t, "primary_key": pk,
                         "fields": [{"name": c, "expression": {"sql": c},
                                     **({"datatype": _TYPES[ty.lower()]} if ty and ty.lower() in _TYPES else {})}
                                    for c, ty, _ in cs if _IDENT.match(c)]})
        for a, rt, b in fks(t):
            if rt in pick:
                rels.append({"name": f"{t}_{a}", "from": t, "to": rt, "from_columns": [a], "to_columns": [b]})
    return {"version": "0.3.0.dev0", "name": conn.name, "datasets": datasets, "relationships": rels}


# ---- the model file itself as a source (decision 95) -------------------------------------------------------------

def _line(text: str, mark) -> tuple[str, int]:
    """The verbatim line a YAML node starts on, and its offset (stripped of indentation)."""
    start = text.rfind("\n", 0, mark.index) + 1
    end = text.find("\n", mark.index)
    line = text[start: end if end >= 0 else len(text)]
    return line.strip(), start + len(line) - len(line.lstrip())


def model_facts(text: str) -> list[tuple[tuple[str, str], str, object, str, int, dict | None]]:
    """(subject (class, label), predicate, object ((class, label) or literal), quote, pos, alias) for an Ossie
    model file. Quotes are whole lines of the file: the `name:`, `source:`, `description:` or `sql:` line."""
    node = yaml.compose(text)
    out = []

    def get(n, key):
        if n is None or not isinstance(n, yaml.MappingNode):
            return None
        for k, v in n.value:
            if k.value == key:
                return v
        return None

    def scalar(n):
        return n.value if isinstance(n, yaml.ScalarNode) else None

    def add(subj, pred, obj, n, alias=None):
        if n is not None:
            q, pos = _line(text, n.start_mark)
            out.append((subj, pred, obj, q, pos, alias))

    def common(subj, n):
        d = get(n, "description")
        if scalar(d):
            add(subj, "summary", " ".join(scalar(d).split()), d)
        ai = get(n, "ai_context")
        syn = get(ai, "synonyms")
        if isinstance(syn, yaml.SequenceNode):
            for s in syn.value:
                if scalar(s):
                    add(subj, "alsoKnownAs", scalar(s), s, {"raw": scalar(s), "lang": None, "code": False})

    def expr(n):
        e = get(n, "expression")
        sql = get(e, "sql") if isinstance(e, yaml.MappingNode) else e
        return (scalar(sql), sql) if scalar(sql) else (None, None)

    datasets = {}
    for d in (get(node, "datasets").value if isinstance(get(node, "datasets"), yaml.SequenceNode) else []):
        name = scalar(get(d, "name"))
        if not name:
            continue
        ds = ("Dataset", name)
        datasets[name] = ds
        src = get(d, "source")
        if scalar(src):
            add(ds, "readsFrom", scalar(src), src)
        common(ds, d)
        for f in (get(d, "fields").value if isinstance(get(d, "fields"), yaml.SequenceNode) else []):
            fname = scalar(get(f, "name"))
            if not fname:
                continue
            fs = ("DataField", f"{name}.{fname}")
            add(fs, "fieldOf", ds, get(f, "name"))
            sql, sn = expr(f)
            if sql:
                add(fs, "expression", sql, sn)
            common(fs, f)
        for m in (get(d, "metrics").value if isinstance(get(d, "metrics"), yaml.SequenceNode) else []):
            mname = scalar(get(m, "name"))
            if mname:
                ms = ("Metric", mname)
                add(ms, "metricOf", ds, get(m, "name"))
                sql, sn = expr(m)
                if sql:
                    add(ms, "expression", sql, sn)
                common(ms, m)
    for r in (get(node, "relationships").value if isinstance(get(node, "relationships"), yaml.SequenceNode) else []):
        fr, to = scalar(get(r, "from")), scalar(get(r, "to"))
        if fr in datasets and to in datasets:
            add(datasets[fr], "joinsTo", datasets[to], get(r, "to"))
    for m in (get(node, "metrics").value if isinstance(get(node, "metrics"), yaml.SequenceNode) else []):
        mname = scalar(get(m, "name"))
        if not mname:
            continue
        ms = ("Metric", mname)
        sql, sn = expr(m)
        if sql:
            add(ms, "expression", sql, sn)
            for ds in sorted({x for x in re.findall(r"\b([A-Za-z_]\w*)\.", sql) if x in datasets}):
                add(ms, "usesDataset", datasets[ds], sn)
        common(ms, m)
    return out
