"""The workspace: one folder per ontology under `~/.owler/` (decision 108).

An ontology is a store home (`config.json`, `owler.db`, `sources/`) directly under the workspace root; its name is the
folder name. A domain made for it (`schema.yaml`, `mappers.py`) may live inside it as `domain/`. The workspace sits
outside every project and outside Owler's checkout, so the same name opens the same store from any folder, and an
MCP server started without a store can list and query all of them.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import paths
from .config import Config

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class WorkspaceError(ValueError):
    pass


def root() -> Path:
    return paths.workspace_root()


def check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise WorkspaceError(f"bad ontology name {name!r}: letters, digits, '.', '_' and '-', not starting with a symbol")
    return name


def home_of(name: str, base: Path | None = None) -> Path:
    return (base or root()) / check_name(name)


def names(base: Path | None = None) -> list[str]:
    """Ontologies in the workspace: folders directly under it that hold a `config.json`."""
    r = base or root()
    if not r.is_dir():
        return []
    return sorted(p.name for p in r.iterdir() if p.is_dir() and (p / "config.json").is_file() and NAME_RE.match(p.name))


def describe(name: str, base: Path | None = None, *, counts: bool = True) -> dict:
    """What an agent needs to pick an ontology: its schema (id, name, version, classes) and, when the store can be
    opened read-only, its size. A store a writer holds open is reported as `locked`, never waited for."""
    home = home_of(name, base)
    cfg = Config.load(home)
    out: dict = {"name": name, "home": str(home), "domain": str(cfg.domain)}
    try:
        from .schema import load_schema
        sch = load_schema(cfg.domain / "schema.yaml")
        out |= {"title": sch.name or sch.id or (cfg.domain.name if cfg.domain.name != "domain" else name), "schema_id": sch.id, "schema_version": sch.version,
                "classes": {c: d.description for c, d in sch.classes.items()}}
    except Exception as e:  # noqa: BLE001 - a broken domain is reported per ontology, the listing goes on
        out["error"] = f"schema: {type(e).__name__}: {e}"
        return out
    if not counts:
        return out
    if not cfg.db_path.exists():
        out["state"] = "empty"
        return out
    try:
        import duckdb
        con = duckdb.connect(str(cfg.db_path), read_only=True)
    except Exception:  # noqa: BLE001 - duckdb.IOException: a writer holds the file
        out["state"] = "locked"
        return out
    try:
        q = lambda sql: con.execute(sql).fetchone()[0]
        out |= {"state": "ready", "sources": q("SELECT count(*) FROM source"), "entities": q("SELECT count(*) FROM entity"),
                "assertions": q("SELECT count(*) FROM assertion WHERE status='accepted' AND retracted_at IS NULL"),
                "last_ingest": str(q("SELECT max(ingested_at) FROM source"))}
    except Exception as e:  # noqa: BLE001
        out |= {"state": "error", "error": f"{type(e).__name__}: {e}"}
    finally:
        con.close()
    return out


def listing(base: Path | None = None, text: str | None = None, counts: bool = True) -> dict:
    items = [describe(n, base, counts=counts) for n in names(base)]
    if text:
        t = text.lower()
        items = [i for i in items if t in json.dumps(i, ensure_ascii=False).lower()]
    return {"workspace": str(base or root()), "ontologies": items}


def import_store(src: Path, name: str, *, base: Path | None = None, domain: Path | None = None,
                 copy_domain: bool = True, move: bool = False) -> dict:
    """Bring an existing store home into the workspace as `name`. The store is copied (or moved) whole; its domain is
    copied into `<name>/domain/` unless it is Owler's bundled reference or `copy_domain` is false. `config.json` is
    rewritten to the new paths. Refuses when the target exists or a writer holds the store."""
    src = src.expanduser().resolve()
    if not (src / "config.json").is_file():
        raise WorkspaceError(f"{src} is not an Owler store (no config.json)")
    dst = home_of(name, base)
    if dst.exists():
        raise WorkspaceError(f"{dst} already exists")
    cfg = Config.load(src)
    dom = (domain or cfg.domain).expanduser().resolve()
    if not (dom / "schema.yaml").is_file():
        raise WorkspaceError(f"no schema.yaml in {dom}; pass --domain")
    db = src / "owler.db"
    if db.exists():
        import duckdb
        try:
            duckdb.connect(str(db), read_only=True).close()
        except Exception as e:
            raise WorkspaceError(f"{db} is open in another owler process (a writer); retry when it has finished") from e
    dst.parent.mkdir(parents=True, exist_ok=True)
    if move:
        shutil.move(str(src), str(dst))
    else:
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.wal", "*.tmp"))
    ref = paths.reference_domain()
    keep_external = (not copy_domain) or (ref is not None and dom == ref.resolve()) or dom.is_relative_to(dst)
    new_dom = dom if keep_external else dst / "domain"
    if not keep_external:
        shutil.copytree(dom, new_dom, ignore=shutil.ignore_patterns("__pycache__"))
    d = json.loads((dst / "config.json").read_text())
    d["home"], d["domain"] = str(dst), str(new_dom)
    (dst / "config.json").write_text(json.dumps(d, indent=2))
    return {"name": name, "home": str(dst), "domain": str(new_dom), "from": str(src), "moved": move,
            "domain_copied": not keep_external}
