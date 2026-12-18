"""Files in an object store as sources (decision 112): `owler ingest s3://BUCKET/PREFIX/ --kind K`.

The material can live in a bucket on AWS S3, MinIO or any S3-compatible service; the ontology stays in the local
store. Where the bucket is and how to sign in come from an `s3` connection in the connections profile (decision 81):

    lake: {kind: s3, endpoint: minio.internal:9000, url_style: path, use_ssl: false, buckets: [notes],
           key_id_env: OWLER_LAKE_KEY_ID, secret_env: OWLER_LAKE_SECRET}

`s3://notes/...` finds `lake` because it lists `notes`; `--connection NAME` picks one explicitly, and a profile with a
single `s3` connection without `buckets` uses it for every bucket. Reads go through DuckDB's `httpfs` extension
(downloaded on first use; `aws` too for `provider: credential_chain`), with a temporary secret that lives only in that
in-memory DuckDB, so no new dependency and no credential written anywhere.

Each object becomes one source, URI `s3://bucket/key`; its bytes are copied into the store's content-addressed folder
like a local file's, so evidence re-verifies offline against what was read. The origin (connection, URL,
`last_modified`) lets `owler drift` compare the store with the bucket now. Owler only reads: it never writes, creates
buckets or manages accounts.
"""

from __future__ import annotations

from typing import NamedTuple

from . import connections
from .connections import Connection

SCHEME = "s3://"
READ_BATCH = 32            # objects per read_blob call: bounds memory while keeping round trips few
_WILD = set("*?[")


class Blob(NamedTuple):
    url: str
    data: bytes
    last_modified: str | None
    connection: str

    @property
    def name(self) -> str:
        return self.url.rsplit("/", 1)[-1]

    @property
    def origin(self) -> dict:
        return {"type": "blob", "connection": self.connection, "url": self.url,
                **({"last_modified": self.last_modified} if self.last_modified else {})}


def is_url(ref: str) -> bool:
    return str(ref).startswith(SCHEME)


def split(url: str) -> tuple[str, str]:
    """`s3://bucket/key` -> (bucket, key)."""
    if not is_url(url):
        raise ValueError(f"{url}: not an {SCHEME} URL")
    bucket, _, key = url[len(SCHEME):].partition("/")
    if not bucket:
        raise ValueError(f"{url}: no bucket")
    return bucket, key


def resolve(url: str, name: str | None = None) -> Connection:
    """The `s3` connection for a URL: the one named, else the one listing the URL's bucket, else the only one."""
    if name:
        c = connections.resolve(name)
        if c.kind != "s3":
            raise ValueError(f"connection {name} is kind {c.kind}, not s3")
        return c
    bucket, _ = split(url)
    prof = connections.load()
    s3 = [c for c in (prof.connections.values() if prof else []) if c.kind == "s3"]
    named = [c for c in s3 if bucket in c.buckets]
    if len(named) > 1:
        raise ValueError(f"bucket {bucket!r} is listed by {', '.join(c.name for c in named)}: pick one with "
                         "--connection")
    if named:
        return named[0]
    if len(s3) == 1 and not s3[0].buckets:
        return s3[0]
    raise ValueError(f"no s3 connection serves bucket {bucket!r}: add it to a connection's `buckets` in the "
                     f"connections profile, or pass --connection ({', '.join(c.name for c in s3) or 'none defined'})")


def _lit(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def secret_sql(conn: Connection) -> str:
    """The DuckDB secret for a connection. Values are quoted literals: CREATE SECRET takes no parameters."""
    parts = ["TYPE s3"]
    if conn.provider:
        parts.append(f"PROVIDER {conn.provider}")
    elif conn.key_id_env:
        parts += [f"KEY_ID {_lit(conn.env(conn.key_id_env))}", f"SECRET {_lit(conn.env(conn.secret_env))}"]
        if conn.session_token_env:
            parts.append(f"SESSION_TOKEN {_lit(conn.env(conn.session_token_env))}")
    if conn.region:
        parts.append(f"REGION {_lit(conn.region)}")
    if conn.endpoint:
        parts.append(f"ENDPOINT {_lit(conn.endpoint)}")
    if conn.url_style:
        parts.append(f"URL_STYLE {_lit(conn.url_style)}")
    if not conn.use_ssl:
        parts.append("USE_SSL false")
    return f"CREATE TEMPORARY SECRET owler_blob ({', '.join(parts)})"


def _db(conn: Connection):
    import duckdb
    db = duckdb.connect()
    try:
        for ext in ["httpfs"] + (["aws"] if conn.provider else []):
            db.execute(f"INSTALL {ext}; LOAD {ext};")
        db.execute(secret_sql(conn))
    except Exception:
        db.close()
        raise
    return db


def target(url: str, pattern: str = "*") -> str:
    """What to list: a URL with wildcards as is; a prefix (ending in `/`, or a bare bucket) joined with `pattern`
    (`*` = this level, `**/*.md` = every level); anything else is one object (or, if no object has that exact key,
    the prefix `url/`)."""
    _, key = split(url)
    if _WILD & set(key):
        return url
    if key == "" or key.endswith("/"):
        return url.rstrip("/") + "/" + pattern.lstrip("/")
    return url


def prefix(url: str, listed: list[str] | None = None) -> str:
    """The folder-like part of a URL, for routing on paths relative to it: up to the last `/` before a wildcard;
    the URL itself when it ends in `/`, names a bare bucket, or is a prefix without `/` that every `listed` object
    sits under; else (one object) up to its last `/`."""
    _, key = split(url)
    cut = min((key.index(c) for c in _WILD if c in key), default=None)
    if cut is None and (not key or (listed and all(u.startswith(url.rstrip("/") + "/") for u in listed))):
        return url.rstrip("/") + "/"
    head = url[: len(url) - len(key) + cut] if cut is not None else url
    return head if head.endswith("/") else head.rsplit("/", 1)[0] + "/"


def _glob(db, url: str) -> list[str]:
    """DuckDB's glob returns a URL without wildcards untouched, without asking the server; with `*` it lists."""
    return [r[0] for r in db.execute("SELECT file FROM glob(?)", [url]).fetchall() if not r[0].endswith("/")]


def list_objects(conn: Connection, url: str, pattern: str = "*") -> list[str]:
    t = target(url, pattern)
    db = _db(conn)
    try:
        if t != url or _WILD & set(split(url)[1]):
            return sorted(_glob(db, t))
        if url in _glob(db, url + "*"):                 # one object: its exact key, else `url/` as a prefix
            return [url]
        return sorted(_glob(db, target(url + "/", pattern)))
    finally:
        db.close()


def read(conn: Connection, urls: list[str]) -> list[Blob]:
    """The objects' bytes, in the order given. A missing object raises (DuckDB's HTTP error)."""
    out: dict[str, Blob] = {}
    db = _db(conn)
    try:
        for i in range(0, len(urls), READ_BATCH):
            for f, content, modified in db.execute(
                    "SELECT filename, content, last_modified::VARCHAR FROM read_blob(?)",
                    [urls[i : i + READ_BATCH]]).fetchall():
                out[f] = Blob(f, bytes(content or b""), modified, conn.name)
    finally:
        db.close()
    return [out[u] for u in urls if u in out]


def exists(conn: Connection, url: str) -> bool:
    """An object at `url`, or at least one object under it as a prefix."""
    db = _db(conn)
    try:
        base = url.rstrip("/")
        return base in _glob(db, base + "*") or bool(_glob(db, base + "/**"))
    finally:
        db.close()


def probe(conn: Connection) -> str | None:
    """None when the service answers for the connection's first bucket (or, without `buckets`, when the secret can
    be built: the keys are set), else the error. Lists a key that cannot exist, so a big bucket costs nothing."""
    try:
        db = _db(conn)
        try:
            if conn.buckets:
                _glob(db, f"{SCHEME}{conn.buckets[0]}/owler-probe-none*")
        finally:
            db.close()
        return None
    except Exception as e:  # noqa: BLE001 - reported to the user as is
        return f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
