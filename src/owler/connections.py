"""Database connections for `format: sql` sources (decision 81): a connections profile, like the models profile.

What to read (the query, and how rows become facts) belongs to the domain: `schema.yaml`. Where to read it from
belongs to the user: `connections.yaml`, found at `OWLER_CONNECTIONS`, `<config dir>/connections.yaml`
(`~/.config/owler/`), or a source checkout's untracked `connections.yaml`; never the current folder.

    version: 1
    connections:
      team_db:   {kind: sqlite, path: ~/data/team.sqlite}
      warehouse: {kind: duckdb, path: ~/data/warehouse.duckdb}
      crm:       {kind: postgres, dsn_env: OWLER_CRM_DSN}     # postgresql://user:pass@host/db, from the environment
      erp:       {kind: mysql, dsn_env: OWLER_ERP_DSN}        # host=... user=... database=...
      lake:      {kind: s3, endpoint: minio.internal:9000, url_style: path, buckets: [notes],
                  key_id_env: OWLER_LAKE_KEY_ID, secret_env: OWLER_LAKE_SECRET}   # files in a bucket (blobs.py)

Every connection is opened read-only. Credentials never live in the file: `dsn_env` names an environment variable
(`OWLER_*` keys may also come from a `.env`, see paths.py). Postgres and MySQL go through DuckDB's `postgres` /
`mysql` extensions (DuckDB downloads them on first use) and run the query in the database's own dialect
(`postgres_query` / `mysql_query`). SQLite uses Python's sqlite3, DuckDB files DuckDB itself.

An `s3` connection is an object store that holds files rather than rows: AWS S3, MinIO or any S3-compatible service
(decision 111, read through DuckDB's `httpfs`, see blobs.py). Keys come from `key_id_env` / `secret_env`
(`session_token_env` too), or `provider: credential_chain` uses the AWS chain (profile, SSO, instance role); neither
means anonymous access. Installing the service, its buckets and its accounts is the user's business, not Owler's.
"""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

KINDS = ("sqlite", "duckdb", "postgres", "mysql", "s3")
FILE_SUFFIXES = {".sqlite": "sqlite", ".sqlite3": "sqlite", ".db": "sqlite", ".duckdb": "duckdb"}


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["sqlite", "duckdb", "postgres", "mysql", "s3"]
    path: str | None = None             # sqlite, duckdb
    dsn_env: str | None = None          # postgres, mysql: the environment variable holding the DSN
    # s3 (decision 111): where the service is and which environment variables hold the keys
    endpoint: str | None = None         # host[:port] of MinIO or another S3-compatible service; none = AWS
    region: str | None = None
    url_style: Literal["vhost", "path"] | None = None   # MinIO usually wants `path`
    use_ssl: bool = True
    key_id_env: str | None = None
    secret_env: str | None = None
    session_token_env: str | None = None
    provider: Literal["credential_chain"] | None = None
    buckets: list[str] = []             # the buckets this connection serves: `s3://BUCKET/...` finds it by them
    name: str = ""                      # filled from the profile key

    @model_validator(mode="after")
    def _fields(self):
        if self.kind in ("sqlite", "duckdb") and not self.path:
            raise ValueError(f"kind {self.kind} needs path")
        if self.kind in ("postgres", "mysql") and not self.dsn_env:
            raise ValueError(f"kind {self.kind} needs dsn_env (the DSN is never written in the file)")
        s3_only = ("endpoint", "region", "url_style", "key_id_env", "secret_env", "session_token_env", "provider",
                   "buckets")
        if self.kind != "s3":
            if extra := [f for f in s3_only if getattr(self, f)]:
                raise ValueError(f"kind {self.kind} does not take {', '.join(extra)} (only kind s3 does)")
            return self
        if self.path or self.dsn_env:
            raise ValueError("kind s3 takes no path or dsn_env: keys come from key_id_env / secret_env")
        if bool(self.key_id_env) != bool(self.secret_env):
            raise ValueError("kind s3 needs key_id_env and secret_env together (or neither, for anonymous access)")
        if self.provider and self.key_id_env:
            raise ValueError("kind s3: provider credential_chain finds the keys itself; drop key_id_env/secret_env")
        return self

    def dsn(self) -> str:
        v = os.environ.get(self.dsn_env or "")
        if not v:
            raise RuntimeError(f"connection {self.name}: environment variable {self.dsn_env} is not set")
        return v

    def env(self, var: str | None) -> str | None:
        if not var:
            return None
        v = os.environ.get(var)
        if not v:
            raise RuntimeError(f"connection {self.name}: environment variable {var} is not set")
        return v

    def describe(self) -> str:
        if self.kind == "s3":
            where = self.endpoint or "aws"
            return f"s3:{where}" + (f" [{', '.join(self.buckets)}]" if self.buckets else "")
        return f"{self.kind}:{Path(self.path).expanduser()}" if self.path else f"{self.kind}:${self.dsn_env}"


class ConnectionsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    connections: dict[str, Connection]

    @model_validator(mode="after")
    def _names(self):
        for k, c in self.connections.items():
            c.name = k
        return self


def candidates() -> list[Path]:
    from .paths import config_dir, source_root
    out = [config_dir() / "connections.yaml"]
    r = source_root()
    if r:
        out.append(r / "connections.yaml")
    return out


def find_file() -> Path | None:
    env = os.environ.get("OWLER_CONNECTIONS")
    if env:
        p = Path(env).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"OWLER_CONNECTIONS points to {p}, which does not exist")
        return p
    return next((p for p in candidates() if p.exists()), None)


def load(path: Path | None = None) -> ConnectionsFile | None:
    path = path or find_file()
    if path is None:
        return None
    try:
        return ConnectionsFile.model_validate(yaml.safe_load(Path(path).read_text()) or {})
    except Exception as e:
        raise ValueError(f"{path}: {e}") from e


def resolve(ref: str) -> Connection:
    """A connection by name from the profile, or a database file given by path (kind from its suffix)."""
    prof = load()
    if prof and ref in prof.connections:
        return prof.connections[ref]
    p = Path(ref).expanduser()
    if p.suffix.lower() in FILE_SUFFIXES and p.is_file():
        return Connection(kind=FILE_SUFFIXES[p.suffix.lower()], path=str(p.resolve()), name=p.stem)
    known = sorted(prof.connections) if prof else []
    raise ValueError(f"no connection {ref!r}: not in the connections profile ({known or 'none found'}) and not a "
                     f"database file ({', '.join(FILE_SUFFIXES)})")


def fetch(conn: Connection, query: str) -> list[dict]:
    """Run a query read-only and return the rows as dicts."""
    if conn.kind == "s3":
        raise ValueError(f"connection {conn.name} is an object store (kind s3): it holds files, not tables; "
                         "use `owler ingest s3://BUCKET/PREFIX/ --connection NAME`")
    if conn.kind == "sqlite":
        p = Path(conn.path).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"connection {conn.name}: {p} does not exist")
        db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)
        try:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(query).fetchall()]
        finally:
            db.close()
    import duckdb
    if conn.kind == "duckdb":
        db = duckdb.connect(str(Path(conn.path).expanduser()), read_only=True)
        sql, params = query, []
    else:
        db = duckdb.connect()
        ext = conn.kind
        db.execute(f"INSTALL {ext}; LOAD {ext};")
        db.execute(f"ATTACH ? AS src (TYPE {ext}, READ_ONLY)", [conn.dsn()])
        sql, params = f"SELECT * FROM {ext}_query('src', ?)", [query]
    try:
        cur = db.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        db.close()


def probe(conn: Connection) -> str | None:
    """None when the connection answers `SELECT 1` (an object store: lists its first bucket), else the error."""
    try:
        if conn.kind == "s3":
            from . import blobs
            return blobs.probe(conn)
        fetch(conn, "SELECT 1 AS ok")
        return None
    except Exception as e:  # noqa: BLE001 - reported to the user as is
        return f"{type(e).__name__}: {e}"


def _plain(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "base64:" + base64.b64encode(bytes(v)).decode()
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


def snapshot(rows: list[dict]) -> bytes:
    """Rows as canonical JSONL, sorted, so the same data always gives the same bytes (and the same source)."""
    lines = sorted(json.dumps({str(k): _plain(v) for k, v in r.items()}, sort_keys=True, ensure_ascii=False)
                   for r in rows)
    return "".join(line + "\n" for line in lines).encode()
