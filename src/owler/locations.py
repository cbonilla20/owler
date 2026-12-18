"""Where an entity lives (decision 92): its `locatedIn*` facts, checked against the systems they name.

- `locatedInTable` "CONNECTION:table" (or schema.table): the connection comes from the connections profile (decision
  81) or is a database file path; the check runs `SELECT * FROM <table> LIMIT 0` read-only. The table name must be a
  plain dotted identifier, so nothing else can be run.
- `locatedInRepo` "REPO:path": REPO is a folder, or the name of a repository this store ingested (`ingest-git`
  origins, decision 88), or given with `repos={name: folder}`; the check is `git cat-file -e HEAD:path`.
- `locatedInObjectStore` "s3://bucket/prefix": checked when an `s3` connection serves the bucket (decision 111):
  an object there, or one right under the prefix; other values are listed unchecked.
- other `locatedIn*` predicates are listed with `checked: false`.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .query import LIVE, find_entity
from .store import Store

PREFIX = "locatedIn"
_TABLE = re.compile(r"^[A-Za-z_][\w$]*(\.[A-Za-z_][\w$]*){0,2}$")


def location_predicates(st: Store) -> list[str]:
    return [p for p in st.schema.predicates if p.startswith(PREFIX)]


def _repos(st: Store) -> dict[str, str]:
    out = {}
    for r in st.conn.execute("SELECT params FROM run WHERE kind='ingest'").fetchall():
        o = json.loads(r["params"] or "{}").get("origin") or {}
        if o.get("repo"):
            out[Path(o["repo"]).name] = o["repo"]
    return out


def check_value(predicate: str, value: str, repos: dict[str, str]) -> dict:
    head, sep, rest = value.partition(":")
    if predicate == "locatedInTable":
        if not sep or not _TABLE.match(rest.strip()):
            return {"ok": False, "detail": "write it as connection:table"}
        from . import connections
        try:
            conn = connections.resolve(head.strip())
            connections.fetch(conn, f"SELECT * FROM {rest.strip()} LIMIT 0")
            return {"ok": True, "detail": f"table {rest.strip()} answers on {conn.name}"}
        except Exception as e:  # noqa: BLE001 - a failed check is the finding
            return {"ok": False, "detail": f"{type(e).__name__}: {str(e)[:160]}"}
    if predicate == "locatedInRepo":
        if not sep or not rest.strip():
            return {"ok": False, "detail": "write it as repo:path"}
        folder = repos.get(head) or head
        if not Path(folder).expanduser().is_dir():
            return {"ok": False, "detail": f"no repository {head!r} (ingest it with ingest-git or pass --repo)"}
        r = subprocess.run(["git", "-C", str(Path(folder).expanduser()), "cat-file", "-e",
                            f"HEAD:{rest.strip().strip('/')}"], capture_output=True, check=False)
        return {"ok": r.returncode == 0, "detail": "exists at HEAD" if r.returncode == 0 else "not at HEAD"}
    if predicate == "locatedInObjectStore" and value.strip().startswith("s3://"):
        from . import blobs
        url = value.strip()
        try:
            conn = blobs.resolve(url)
        except Exception as e:  # noqa: BLE001 - no connection for the bucket: listed, not failed
            return {"ok": None, "detail": f"not checked: {str(e)[:160]}"}
        try:
            ok = blobs.exists(conn, url)
        except Exception as e:  # noqa: BLE001 - a failed check is the finding
            return {"ok": False, "detail": f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"}
        return {"ok": ok, "detail": f"{'found' if ok else 'nothing'} at {url} on {conn.name}"}
    return {"ok": None, "detail": "not checked"}


def locate(st: Store, ref: str | None = None, cls: str | None = None, check: bool = True,
           repos: dict[str, str] | None = None) -> dict:
    """The location facts of one entity (`ref`) or of every entity, each with its check result."""
    preds = location_predicates(st)
    if not preds:
        return {"error": "the schema has no locatedIn* predicates (add extends: [locations])"}
    where, params = "", {"t": None}
    if ref is not None:
        e = find_entity(st, ref, cls)
        if not e:
            return {"error": f"entity not found: {ref}"}
        where, params["e"] = " AND a.subject=$e", e["id"]
    ph = ",".join(f"$p{i}" for i in range(len(preds)))
    params |= {f"p{i}": p for i, p in enumerate(preds)}
    rows = st.conn.execute(
        f"SELECT a.id, a.predicate, a.object, e.class, e.canonical_key, e.label FROM assertion a JOIN entity e "
        f"ON e.id=a.subject WHERE NOT a.object_is_entity AND a.predicate IN ({ph}){where} AND {LIVE} "
        f"ORDER BY e.label, a.predicate, a.object", params).fetchall()
    rp = {**_repos(st), **(repos or {})}
    out = []
    for r in rows:
        item = {"entity": {"class": r["class"], "key": r["canonical_key"], "label": r["label"]},
                "kind": r["predicate"][len(PREFIX):], "predicate": r["predicate"], "value": r["object"],
                "assertion_id": r["id"]}
        if check:
            item |= check_value(r["predicate"], r["object"], rp)
        out.append(item)
    bad = sum(1 for i in out if i.get("ok") is False)
    return {"locations": len(out), "failed": bad, "results": out}
