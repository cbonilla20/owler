"""DuckDB system of record. One file; ACID transactions; embeddings are FLOAT[n] columns (brute-force cosine).

Single-writer: only one process may hold the file read-write. Readers (`mcp`, `search`, `sql`, ...) open it
read-only; they cannot run while an ingest holds the write lock, and vice versa.
"""

from __future__ import annotations

import duckdb

from .config import Config


class Row(dict):
    """dict row that also supports positional access (row[0])."""

    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


class Result:
    def __init__(self, rows: list[Row], rowcount: int = 0):
        self.rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class DB:
    """Thin wrapper: eager, name-addressable rows, so nested queries cannot invalidate an open result."""

    def __init__(self, con: duckdb.DuckDBPyConnection, read_only: bool):
        self.con, self.read_only = con, read_only

    def execute(self, sql: str, params=None) -> Result:
        cur = self.con.execute(sql, params) if params is not None else self.con.execute(sql)
        if cur.description is None:
            return Result([])
        names = [d[0] for d in cur.description]
        return Result([Row(zip(names, r)) for r in cur.fetchall()])

    def close(self) -> None:
        self.con.close()


DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, started_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP),
  params TEXT, stats TEXT);
CREATE TABLE IF NOT EXISTS source(
  id TEXT PRIMARY KEY, namespace TEXT NOT NULL, sha256 TEXT NOT NULL, kind TEXT NOT NULL,
  uri TEXT NOT NULL, size BIGINT NOT NULL, ingested_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP),
  doc_entity TEXT,
  UNIQUE(namespace, sha256, kind));
CREATE TABLE IF NOT EXISTS chunk(
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source(id),
  ord INTEGER NOT NULL, text TEXT NOT NULL, locator TEXT NOT NULL,
  UNIQUE(source_id, ord));
CREATE TABLE IF NOT EXISTS entity(
  id TEXT PRIMARY KEY, namespace TEXT NOT NULL, class TEXT NOT NULL,
  canonical_key TEXT, label TEXT NOT NULL, created_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP),
  run_id TEXT, embedding FLOAT[{dim}],
  UNIQUE(namespace, class, canonical_key));
CREATE TABLE IF NOT EXISTS alias(
  entity_id TEXT NOT NULL REFERENCES entity(id), norm TEXT NOT NULL, raw TEXT NOT NULL,
  lang TEXT, code BOOLEAN DEFAULT false,
  PRIMARY KEY(entity_id, norm));
CREATE TABLE IF NOT EXISTS assertion(
  id TEXT PRIMARY KEY, namespace TEXT NOT NULL,
  subject TEXT NOT NULL REFERENCES entity(id), predicate TEXT NOT NULL,
  object TEXT NOT NULL, object_is_entity BOOLEAN NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('fact','observation','inference')),
  status TEXT NOT NULL CHECK(status IN ('accepted','quarantined','retracted')),
  valid_from TEXT, valid_to TEXT,
  recorded_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP),
  retracted_at TIMESTAMP, schema_ver TEXT NOT NULL, s1_rank DOUBLE, origin TEXT NOT NULL,
  reason TEXT, run_id TEXT);
CREATE TABLE IF NOT EXISTS evidence(
  id TEXT PRIMARY KEY, assertion_id TEXT NOT NULL REFERENCES assertion(id),
  source_id TEXT NOT NULL REFERENCES source(id), chunk_id TEXT NOT NULL REFERENCES chunk(id),
  anchor_type TEXT NOT NULL, anchor TEXT NOT NULL, quote TEXT NOT NULL, context_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposal(
  id TEXT PRIMARY KEY, namespace TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected')),
  created_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP), run_id TEXT,
  decided_at TIMESTAMP, decided_by TEXT, decision_note TEXT, result_id TEXT);
CREATE TABLE IF NOT EXISTS llm_cache(
  key TEXT PRIMARY KEY, response TEXT NOT NULL, created_at TIMESTAMP DEFAULT CAST(now() AS TIMESTAMP));
"""

TABLES = ["meta", "run", "source", "chunk", "entity", "alias", "assertion", "evidence", "proposal", "llm_cache"]


class DatabaseLocked(RuntimeError):
    pass


def connect(cfg: Config, read_only: bool = False) -> DB:
    cfg.home.mkdir(parents=True, exist_ok=True)
    if read_only and not cfg.db_path.exists():
        raise FileNotFoundError(f"no database at {cfg.db_path}; run `owler ingest` or `owler demo` first")
    try:
        con = duckdb.connect(str(cfg.db_path), read_only=read_only)
    except duckdb.IOException as e:
        raise DatabaseLocked(
            "database is locked by another owler process (DuckDB allows one writer, or many read-only readers). "
            f"Stop the other process (for example `owler mcp`) and retry. Detail: {str(e)[:120]}") from e
    return DB(con, read_only)


# ---- store format (roadmap step 16) ----------------------------------------------------------------------------
# `meta.store_format` says which shape the tables have. A store from before the key is format 0. Each migration
# brings a store from format n-1 to n; migrations are idempotent (safe on a fresh store, which the DDL above already
# creates in the current shape). Writers migrate on open; readers refuse a format they do not know (`owler migrate`).

STORE_FORMAT = 3


def _m1_review_trail(conn: DB) -> None:
    for col, typ in (("decided_at", "TIMESTAMP"), ("decided_by", "TEXT"), ("decision_note", "TEXT"), ("result_id", "TEXT")):
        conn.execute(f"ALTER TABLE proposal ADD COLUMN IF NOT EXISTS {col} {typ}")


def _m2_doc_entity(conn: DB) -> None:
    conn.execute("ALTER TABLE source ADD COLUMN IF NOT EXISTS doc_entity TEXT")   # filled by Engine.backfill_doc_entities


def _m3_alias_lang(conn: DB) -> None:
    conn.execute("ALTER TABLE alias ADD COLUMN IF NOT EXISTS lang TEXT")
    conn.execute("ALTER TABLE alias ADD COLUMN IF NOT EXISTS code BOOLEAN DEFAULT false")


MIGRATIONS = [(1, "proposal review trail (decided_at, decided_by, decision_note, result_id)", _m1_review_trail),
              (2, "source.doc_entity: the entity a document defines (decision 65)", _m2_doc_entity),
              (3, "alias.lang and alias.code: a name's language, or that it is an identifier in code (decision 90)",
               _m3_alias_lang)]
assert [n for n, _, _ in MIGRATIONS] == list(range(1, STORE_FORMAT + 1))


class StoreFormatError(RuntimeError):
    pass


def store_format(conn: DB) -> int:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='store_format'").fetchone()
    except Exception:  # noqa: BLE001 - no meta table: an empty or foreign file, treated as format 0
        return 0
    return int(row["value"]) if row else 0


def check_format(conn: DB) -> int:
    """For read-only opens: the store must have exactly this code's format."""
    n = store_format(conn)
    if n > STORE_FORMAT:
        raise StoreFormatError(f"store format {n} is newer than this owler understands ({STORE_FORMAT}): upgrade owler")
    if n < STORE_FORMAT:
        raise StoreFormatError(f"store format {n} is older than this owler's ({STORE_FORMAT}): run `owler migrate` "
                               "once (or any write command), then retry")
    return n


def migrate(conn: DB, from_format: int | None = None) -> tuple[int, int]:
    """Apply every migration above the store's format and record the new one. Returns (before, after)."""
    before = store_format(conn) if from_format is None else from_format
    if before > STORE_FORMAT:
        raise StoreFormatError(f"store format {before} is newer than this owler understands ({STORE_FORMAT}): upgrade owler")
    for n, _, fn in MIGRATIONS:
        if n > before:
            fn(conn)
    conn.execute("INSERT OR REPLACE INTO meta VALUES('store_format', ?)", (str(STORE_FORMAT),))
    return before, STORE_FORMAT


def init_db(conn: DB, dim: int, embed_id: str) -> tuple[int, int]:
    """Create or upgrade the tables (writers only). Returns (format before, format after)."""
    fresh = conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_name='entity'").fetchone()[0] == 0
    before = STORE_FORMAT if fresh else store_format(conn)
    if before > STORE_FORMAT:
        raise StoreFormatError(f"store format {before} is newer than this owler understands ({STORE_FORMAT}): upgrade owler")
    conn.execute(DDL.format(dim=dim))
    migrated = migrate(conn, before)
    row = conn.execute("SELECT value FROM meta WHERE key='embed_dim'").fetchone()
    if row and int(row["value"]) != dim:
        raise RuntimeError(f"database was initialised with embed_dim={row['value']}, config says {dim}")
    if not row:
        conn.execute("INSERT INTO meta VALUES('embed_dim', ?)", (str(dim),))
        conn.execute("INSERT INTO meta VALUES('embed_id', ?)", (embed_id,))
    return migrated
