"""Read context: a store's config, schema, connection and embedder. Nothing that writes, extracts or runs domain code.

Every read path (query, report, evaluate, contradictions, dashboard, MCP, `search`, `sql`, ...) takes a `Store`.
`engine.Engine` is the write path built on top of one. A read-only `Store` never imports the domain's `mappers.py`,
so the "mappers run unsandboxed" risk only applies to commands that ingest (roadmap step 14).
"""

from __future__ import annotations

from .align import norm_alias
from .config import Config
from .db import DB, check_format, connect, init_db
from .embed import Embedder, make_embedder
from .schema import Schema, load_schema


class Store:
    def __init__(self, cfg: Config, *, read_only: bool = False, embedder: Embedder | None = None):
        self.cfg = cfg
        self.schema: Schema = load_schema(cfg.domain / "schema.yaml")
        self.embedder = embedder or make_embedder(cfg)
        self.read_only = read_only
        self.conn: DB = connect(cfg, read_only=read_only)
        try:
            if read_only:
                check_format(self.conn)      # a reader cannot migrate: it refuses a shape it does not know
                self.migrated = None
            else:
                self.migrated = init_db(self.conn, self.embedder.dim, self.embedder.ident)   # (before, after)
        except Exception:
            self.conn.close()
            raise
        self.after_write = None     # optional callable(store), run by writers after a successful write (decision 63)

    def close(self) -> None:
        self.conn.close()

    def wrote(self) -> None:
        """Called after a write succeeded; runs the post-write hook, if any (the dashboard refresh)."""
        if self.after_write:
            self.after_write(self)

    def find_entity(self, cls: str, key: str | None, label: str | None) -> str | None:
        """Existing entity by exact key or normalised alias; never by embedding (a read must not guess)."""
        if cls not in self.schema.classes:
            return None
        k = self.schema.normalize_key(cls, key or label or "") if (key or label) else None
        if k:
            r = self.conn.execute("SELECT id FROM entity WHERE namespace=? AND class=? AND canonical_key=?",
                                  (self.cfg.namespace, cls, k)).fetchone()
            if r:
                return r["id"]
        rows = self.conn.execute("SELECT DISTINCT e.id FROM alias a JOIN entity e ON e.id=a.entity_id "
                                 "WHERE e.namespace=? AND e.class=? AND a.norm=?",
                                 (self.cfg.namespace, cls, norm_alias(label or key or ""))).fetchall()
        return rows[0]["id"] if len(rows) == 1 else None
