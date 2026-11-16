"""Rows to facts without Python (decision 80): the `map:` block of a tabular source in `schema.yaml`.

A tabular source (`format: csv`, `json` or `sql`) is chunked one row per chunk; the chunk text is the row as canonical
JSON (sorted keys). A `map:` lists, per row, the entities the row describes and their facts:

    sources:
      people:
        format: sql
        query: SELECT handle, full_name, team_id, joined FROM people
        map:
          - class: Person
            key: "@{handle}"                    # templates over the row's columns
            valid_from: "{joined}"              # optional; cut to a date
            facts:
              name: "{full_name}"               # a literal
              memberOf: {class: Team, key: "team/{team_id}"}       # a link (key, or label for unkeyed classes)

A fact whose template names an empty or missing column is skipped. Its quote is the `"column": value` pair of the
first column the object's template names (the subject's key column for a constant), so it is verbatim in the chunk
and re-verifies like any other quote.
"""

from __future__ import annotations

import json
import string

from pydantic import BaseModel, ConfigDict, Field

from .models import Candidate, Record, Ref


class RefMap(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    cls: str = Field(alias="class")
    key: str | None = None              # template for the key (classes with a key_pattern)
    label: str | None = None            # template for the name (unkeyed classes, e.g. Component)


class RowMap(RefMap):
    facts: dict[str, str | RefMap] = Field(default_factory=dict)
    valid_from: str | None = None       # template; the first 10 characters are kept (YYYY-MM-DD)


def fields(template: str) -> list[str]:
    """Column names a template uses, in order."""
    return [f for _, f, _, _ in string.Formatter().parse(template) if f]


def fill(template: str, row: dict) -> str | None:
    """The template filled from the row, or None when a column it names is missing or empty."""
    vals = {}
    for f in fields(template):
        v = row.get(f)
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        vals[f] = v
    return template.format(**vals)


def pair(row: dict, column: str) -> str:
    """`"column": value` exactly as it appears in the row's canonical JSON."""
    return f"{json.dumps(column, ensure_ascii=False)}: {json.dumps(row[column], ensure_ascii=False, sort_keys=True)}"


def _ref(m: RefMap, row: dict) -> Ref | None:
    if m.key is not None:
        k = fill(m.key, row)
        return Ref(m.cls, key=k) if k else None
    lab = fill(m.label or "", row)
    return Ref(m.cls, label=lab) if lab else None


def _quote(row: dict, *templates: str | None) -> str:
    for t in templates:
        for f in fields(t or ""):
            if f in row:
                return pair(row, f)
    return Record.canon_json(row)[:300]


def candidates(maps: list[RowMap], rec: Record) -> list[Candidate]:
    row = rec.data or {}
    out = []
    for m in maps:
        subj = _ref(m, row)
        if subj is None:
            continue
        when = fill(m.valid_from, row) if m.valid_from else None
        when = str(when)[:10] if when else None
        subj_t = m.key if m.key is not None else m.label
        for pred, spec in m.facts.items():
            if isinstance(spec, RefMap):
                obj = _ref(spec, row)
                q = _quote(row, spec.key if spec.key is not None else spec.label, subj_t)
            else:
                obj = fill(spec, row)
                q = _quote(row, spec, subj_t)
            if obj is not None:
                out.append(Candidate(subj, pred, obj, quote=q, valid_from=when, origin="s0"))
    return out


def check(maps: list[RowMap], schema, source: str) -> list[str]:
    """Schema errors in one source's `map:` (called from Schema.validate_self)."""
    errs = []

    def cls_ok(m: RefMap, where: str) -> bool:
        if m.cls not in schema.classes:
            errs.append(f"source {source}: {where} class {m.cls} undefined")
            return False
        if (m.key is None) == (m.label is None):
            errs.append(f"source {source}: {where} {m.cls} needs exactly one of key or label")
        elif m.key is not None and not schema.classes[m.cls].key_pattern:
            errs.append(f"source {source}: {where} {m.cls} has no key_pattern: use label")
        return True

    for i, m in enumerate(maps):
        if not cls_ok(m, f"map[{i}]"):
            continue
        for p, spec in m.facts.items():
            d = schema.predicates.get(p)
            if d is None:
                errs.append(f"source {source}: map[{i}] predicate {p} undefined")
                continue
            if not set(schema.ancestors(m.cls)) & set(d.domains()):
                errs.append(f"source {source}: map[{i}] predicate {p} does not apply to {m.cls}")
            if isinstance(spec, RefMap):
                if cls_ok(spec, f"map[{i}].{p}") and not set(schema.ancestors(spec.cls)) & set(d.ranges()):
                    errs.append(f"source {source}: map[{i}].{p} range is {d.ranges()}, not {spec.cls}")
            elif not schema.is_literal_range(p):
                errs.append(f"source {source}: map[{i}].{p} links to {d.ranges()}: give {{class, key|label}}")
    return errs
