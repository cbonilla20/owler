"""Human/agent review of proposals: accept or reject quarantined facts, entity merges and schema suggestions.

Rules:
- Accepting a quarantined fact re-runs the normal commit, so the quote must still exist in the source and the
  structural + SHACL gate must still pass. Only the *judgement* rejections can be overridden (low support,
  non-factual modality, low triage confidence). Hard-rule rejections cannot be accepted: fix the data or the schema.
- Accepting a schema proposal does NOT edit schema.yaml (it is the single source of truth, changed by a person or a
  coding agent, then re-ingested). The result says so.
- A refused candidate whose content is right but whose form is wrong (class, predicate, name, quote) can be
  *corrected*: the corrected fact goes through the full commit again (quote in the chunk, schema, gate) and is stored
  with origin `review`, so it never counts as model output. Hard rules still hold; only the candidate changes.
- An entity named by an identifier (a diagram node ID) can be *relabelled*; the old name stays as an alias.
- Every decision records who, when and why.
"""

from __future__ import annotations

import functools
import json
import re
from contextlib import contextmanager

from .align import norm_alias
from .engine import Engine, Stats
from .ids import new_id
from .models import Candidate, Ref

OVERRIDABLE = ("low_support", "non_factual:", "low_triage_confidence")


class ReviewError(Exception):
    pass


def allow(actor: str, action: str, proposal: dict) -> bool:
    """Authorization hook. Always true in the MVP; the call sites exist so a policy can be added later."""
    return True


def _writes(fn):
    """A review decision that went through runs the store's post-write hook (the dashboard refresh, decision 63),
    from the CLI and from MCP alike. A refused decision raises first and leaves the page alone."""
    @functools.wraps(fn)
    def inner(eng, *a, **kw):
        res = fn(eng, *a, **kw)
        eng.wrote()
        return res
    return inner


def _load(eng: Engine, pid: str) -> tuple[dict, dict]:
    row = eng.conn.execute("SELECT * FROM proposal WHERE id=? AND namespace=?", (pid, eng.cfg.namespace)).fetchone()
    if not row:
        raise ReviewError(f"no proposal {pid!r}")
    return dict(row), json.loads(row["payload"])


def _decide(eng: Engine, pid: str, status: str, actor: str, note: str | None, result_id: str | None = None) -> None:
    eng.conn.execute(
        "UPDATE proposal SET status=?, decided_at=CAST(now() AS TIMESTAMP), decided_by=?, decision_note=?, result_id=? "
        "WHERE id=?", (status, actor, note, result_id, pid))
    with open(eng.cfg.proposals_path, "a") as f:
        f.write(json.dumps({"id": pid, "status": status, "decided_by": actor, "note": note, "result": result_id}) + "\n")


def show(eng: Engine, pid: str) -> dict:
    row, payload = _load(eng, pid)
    out = {"id": pid, "kind": row["kind"], "status": row["status"], **payload}
    if row["decided_by"]:
        out["decision"] = {"by": row["decided_by"], "at": str(row["decided_at"]), "note": row["decision_note"],
                           "result": row["result_id"]}
    if row["kind"] == "quarantine" and payload.get("chunk_id"):
        ch = eng.conn.execute("SELECT text FROM chunk WHERE id=?", (payload["chunk_id"],)).fetchone()
        if ch and payload.get("quote"):
            i = ch["text"].find(payload["quote"])
            out["context"] = ch["text"][max(0, i - 120): i + len(payload["quote"]) + 120] if i >= 0 else ch["text"][:300]
    if row["kind"] == "merge":
        for k in ("new", "near"):
            e = eng.conn.execute("SELECT class, canonical_key, label FROM entity WHERE id=?", (payload[k],)).fetchone()
            out[f"{k}_entity"] = dict(e) if e else None
    return out


def _ref(d) -> Ref | str:
    return Ref(**d) if isinstance(d, dict) else d


@contextmanager
def _judgement_overridden(eng: Engine):
    """Reviewed facts skip the categorizer's support floor; every other check still runs."""
    old, eng.support_waived = eng.support_waived, True    # also over a per-predicate support_min (decision 64)
    try:
        yield
    finally:
        eng.support_waived = old


def _drop_new_proposals(eng: Engine, run_id: str) -> None:
    """A failed re-commit quarantines itself again; remove that duplicate so the queue does not grow."""
    ids = [r["id"] for r in eng.conn.execute("SELECT id FROM proposal WHERE run_id=?", (run_id,))]
    if not ids:
        return
    eng.conn.execute("DELETE FROM proposal WHERE run_id=?", (run_id,))
    p = eng.cfg.proposals_path
    if p.exists():
        keep = [ln for ln in p.read_text().splitlines() if json.loads(ln).get("id") not in set(ids)]
        p.write_text("".join(ln + "\n" for ln in keep))


@_writes
def accept(eng: Engine, pid: str, actor: str = "cli", note: str | None = None) -> dict:
    row, payload = _load(eng, pid)
    if row["status"] != "pending":
        raise ReviewError(f"proposal {pid} is already {row['status']}")
    if not allow(actor, "accept", row):
        raise ReviewError(f"{actor!r} may not accept {row['kind']} proposals")
    kind = row["kind"]
    if kind == "quarantine":
        return _accept_quarantine(eng, pid, payload, actor, note)
    if kind == "merge":
        return _accept_merge(eng, pid, payload, actor, note)
    if kind == "schema":
        _decide(eng, pid, "accepted", actor, note)
        return {"id": pid, "status": "accepted", "applied": False,
                "next": f"schema.yaml was NOT changed. Add the {payload.get('what')} {payload.get('name')!r} there "
                        "(bump version), then re-ingest the sources that mentioned it."}
    raise ReviewError(f"unknown proposal kind {kind!r}")


def _accept_quarantine(eng: Engine, pid: str, p: dict, actor: str, note: str | None) -> dict:
    reason = p.get("reason", "")
    if not reason.startswith(OVERRIDABLE):
        raise ReviewError(f"reason {reason!r} is a hard rule and cannot be accepted. Fix the data or schema.yaml and "
                          "re-ingest; reject this proposal if it is wrong.")
    cand = Candidate(subject=Ref(**p["subject"]), predicate=p["predicate"], object=_ref(p["object"]), quote=p.get("quote"),
                     origin=p.get("origin", "s1"), s1_rank=p.get("s1_rank"), chunk_id=p.get("chunk_id"),
                     kind="observation" if reason == "low_triage_confidence" else "fact", modality="factual")
    run_id = f"review:{pid}"
    with _judgement_overridden(eng):
        out = eng.commit(cand, run_id, Stats())
    if out.status not in ("accepted", "duplicate"):
        _drop_new_proposals(eng, run_id)
        raise ReviewError(f"re-commit was refused: {out.reason}. The proposal stays pending.")
    _decide(eng, pid, "accepted", actor, note, out.assertion_id)
    return {"id": pid, "status": "accepted", "assertion": out.assertion_id, "commit": out.status, "overrode": reason}


def _accept_merge(eng: Engine, pid: str, p: dict, actor: str, note: str | None) -> dict:
    new, near = p["new"], p["near"]
    c = eng.conn
    en = c.execute("SELECT * FROM entity WHERE id=?", (new,)).fetchone()
    eo = c.execute("SELECT * FROM entity WHERE id=?", (near,)).fetchone()
    if not en or not eo:
        raise ReviewError("one of the entities no longer exists (already merged?)")
    if new == near or (en["class"] != eo["class"] and p.get("reason") != "cross_class"):
        raise ReviewError("entities are of different classes; refusing to merge")
    # DuckDB cannot update assertion.subject (a foreign key) while evidence references the row: an UPDATE of an
    # indexed column is a delete plus an insert. So a fact the removed entity is the subject of moves as a copy with
    # a new id that takes over its evidence; the original is retracted here and deleted after the commit.
    moved = c.execute("SELECT * FROM assertion WHERE subject=?", (new,)).fetchall()
    c.execute("BEGIN TRANSACTION")
    try:
        for a in moved:
            cols = list(a.keys())
            vals = [new_id("A") if k == "id" else near if k == "subject" else a[k] for k in cols]
            c.execute(f"INSERT INTO assertion({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", vals)
            c.execute("UPDATE evidence SET assertion_id=? WHERE assertion_id=?", (vals[cols.index("id")], a["id"]))
            c.execute("UPDATE assertion SET status='retracted', retracted_at=CAST(now() AS TIMESTAMP), reason=? "
                      "WHERE id=?", (f"moved by merge {pid}", a["id"]))
        c.execute("UPDATE assertion SET object=? WHERE object=? AND object_is_entity", (near, new))
        c.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) SELECT ?, norm, raw FROM alias WHERE entity_id=?",
                  (near, new))
        c.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) VALUES(?,?,?)", (near, norm_alias(en["label"]), en["label"]))
        c.execute("DELETE FROM alias WHERE entity_id=?", (new,))
        dupes = c.execute(
            "SELECT subject, predicate, object, list(id ORDER BY recorded_at, id) ids FROM assertion "
            "WHERE status='accepted' AND retracted_at IS NULL GROUP BY subject, predicate, object HAVING count(*)>1").fetchall()
        for d in dupes:
            keep, *drop = d["ids"]
            for a in drop:
                c.execute("UPDATE evidence SET assertion_id=? WHERE assertion_id=?", (keep, a))
                c.execute("UPDATE assertion SET status='retracted', retracted_at=CAST(now() AS TIMESTAMP), "
                          "reason='merged duplicate' WHERE id=?", (a,))
        for pred, d in eng.schema.predicates.items():
            for col, other, one in (("subject", "object", d.one_object()), ("object", "subject", d.one_subject())):
                if not one:
                    continue
                n = c.execute(f"SELECT count(DISTINCT {other}) n FROM assertion WHERE {col}=? AND predicate=? "
                              "AND status='accepted' AND retracted_at IS NULL", (near, pred)).fetchone()["n"]
                if n > 1:
                    side = "values" if col == "subject" else "subjects"
                    raise ReviewError(f"merging would give {eo['label']!r} {n} {side} for one-value predicate {pred!r}; "
                                      "resolve that conflict first")
        c.execute("UPDATE proposal SET status='rejected', decided_by=?, decided_at=CAST(now() AS TIMESTAMP), decision_note=? "
                  "WHERE kind='merge' AND status='pending' AND id<>? AND (payload LIKE ? OR payload LIKE ?)",
                  (actor, "superseded by merge " + pid, pid, f'%"new": "{new}"%', f'%"near": "{new}"%'))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    # DuckDB checks foreign keys against the pre-transaction state, so the deletes need their own statements.
    # If they fail, retracted copies and an unreferenced entity remain; the merge itself is already complete.
    try:
        for a in moved:
            c.execute("DELETE FROM assertion WHERE id=?", (a["id"],))
        c.execute("DELETE FROM entity WHERE id=?", (new,))
    except Exception:  # noqa: BLE001, S110 - leftovers are retracted and harmless
        pass
    _decide(eng, pid, "accepted", actor, note, near)
    return {"id": pid, "status": "accepted", "merged": {"removed": new, "kept": near}, "duplicates_retracted": len(dupes)}


@_writes
def reject(eng: Engine, pid: str, actor: str = "cli", note: str | None = None) -> dict:
    row, _ = _load(eng, pid)
    if row["status"] != "pending":
        raise ReviewError(f"proposal {pid} is already {row['status']}")
    if not allow(actor, "reject", row):
        raise ReviewError(f"{actor!r} may not reject {row['kind']} proposals")
    _decide(eng, pid, "rejected", actor, note)
    return {"id": pid, "status": "rejected"}


@_writes
def reject_where(eng: Engine, kind: str, reason_prefix: str | None, actor: str, note: str | None) -> dict:
    """Bulk dismissal, e.g. every `low_support` quarantine after you decided the categorizer was right."""
    n = 0
    for p in [dict(r) for r in eng.conn.execute("SELECT id, payload FROM proposal WHERE kind=? AND status='pending'", (kind,))]:
        reason = json.loads(p["payload"]).get("reason", "")
        if reason_prefix is None or reason.startswith(reason_prefix):
            reject(eng, p["id"], actor, note)
            n += 1
    return {"rejected": n}


def parse_ref(eng: Engine, spec: str) -> Ref | str:
    """"Class:ref" -> an entity reference (key for keyed classes, label otherwise); anything else is a literal."""
    m = re.match(r"^([A-Z][A-Za-z]+):(.+)$", spec.strip())
    if m and m.group(1) in eng.schema.classes:
        cls, ref = m.group(1), m.group(2).strip()
        return Ref(cls, key=ref) if eng.schema.classes[cls].key_pattern else Ref(cls, label=ref)
    return spec


@_writes
def correct(eng: Engine, pid: str, actor: str = "cli", note: str | None = None, subject: str | None = None,
            predicate: str | None = None, obj: str | None = None, quote: str | None = None) -> dict:
    """Accept a refused candidate in corrected form. The original payload is kept on the proposal."""
    row, p = _load(eng, pid)
    if row["kind"] != "quarantine":
        raise ReviewError("only refused candidates (kind quarantine) can be corrected")
    if row["status"] != "pending":
        raise ReviewError(f"proposal {pid} is already {row['status']}")
    if not allow(actor, "correct", row):
        raise ReviewError(f"{actor!r} may not correct proposals")
    if not (subject or predicate or obj or quote):
        raise ReviewError("nothing to correct: give --subject, --predicate, --object or --quote")
    if not note:
        raise ReviewError("a correction needs a note saying why")
    subj = parse_ref(eng, subject) if subject else Ref(**p["subject"])
    if not isinstance(subj, Ref):
        raise ReviewError(f"subject {subject!r} must be Class:ref with a class from schema.yaml")
    cand = Candidate(subject=subj, predicate=predicate or p["predicate"],
                     object=parse_ref(eng, obj) if obj else _ref(p["object"]), quote=quote or p.get("quote"),
                     origin="review", chunk_id=p.get("chunk_id"), kind="fact", modality="factual")
    run_id = f"review:{pid}"
    out = eng.commit(cand, run_id, Stats())
    if out.status not in ("accepted", "duplicate"):
        _drop_new_proposals(eng, run_id)
        raise ReviewError(f"the corrected fact was refused: {out.reason}. The proposal stays pending.")
    changed = {k: v for k, v in (("subject", subject), ("predicate", predicate), ("object", obj), ("quote", quote)) if v}
    _decide(eng, pid, "accepted", actor, f"corrected {json.dumps(changed, ensure_ascii=False)}: {note}", out.assertion_id)
    return {"id": pid, "status": "accepted", "corrected": changed, "assertion": out.assertion_id, "commit": out.status,
            "was": {"reason": p.get("reason"), "fact": [p["subject"], p["predicate"], p["object"]]}}


@_writes
def relabel(eng: Engine, ref: str, label: str, actor: str = "cli", note: str | None = None) -> dict:
    """Give an entity a readable name. The old name stays as an alias, so search and matching still find it."""
    r = parse_ref(eng, ref)
    if not isinstance(r, Ref):
        raise ReviewError(f"{ref!r} must be Class:ref")
    c = eng.conn
    rows = c.execute("SELECT DISTINCT e.* FROM entity e LEFT JOIN alias a ON a.entity_id=e.id WHERE e.namespace=? AND "
                     "e.class=? AND (e.canonical_key=? OR e.label=? OR a.norm=?)",
                     (eng.cfg.namespace, r.cls, r.key, r.key or r.label, norm_alias(r.key or r.label or ""))).fetchall()
    if len(rows) != 1:
        raise ReviewError(f"{ref!r} matches {len(rows)} entities; give the exact current name")
    e = rows[0]
    taken = c.execute("SELECT e.id FROM entity e JOIN alias a ON a.entity_id=e.id WHERE e.namespace=? AND e.class=? "
                      "AND a.norm=? AND e.id<>?", (eng.cfg.namespace, r.cls, norm_alias(label), e["id"])).fetchall()
    if taken:
        raise ReviewError(f"another {r.cls} is already called {label!r} ({taken[0]['id']}); merge them instead")
    pid = eng.propose("relabel", {"entity": e["id"], "class": r.cls, "old": e["label"], "new": label}, None)
    c.execute("UPDATE entity SET label=? WHERE id=?", (label, e["id"]))
    c.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) VALUES(?,?,?)", (e["id"], norm_alias(label), label))
    c.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) VALUES(?,?,?)", (e["id"], norm_alias(e["label"]), e["label"]))
    _decide(eng, pid, "accepted", actor, note, e["id"])
    return {"entity": e["id"], "class": r.cls, "old": e["label"], "new": label, "proposal": pid}
