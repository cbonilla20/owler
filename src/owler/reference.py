"""The reference domain's inputs, in one place for `demo`, `smoke` and the tests (examples/software-gold50).

Files first (issues, git log, ADRs), then the tables of `data/team.sql` (decisions 80, 81): the SQL text is loaded
into a SQLite file next to the store and every `format: sql` source of the schema is read from it with `ingest_db`,
as a user's own database would be.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .connections import Connection


def file_steps(domain: Path) -> list[tuple[str, Path]]:
    data = domain / "data"
    return [("github_issues", data / "issues.json"), ("git_log", data / "git_log.txt")] + \
           [("adr", p) for p in sorted((data / "adr").glob("*.md"))]


def team_db(domain: Path, home: Path) -> Connection | None:
    """`data/team.sql` loaded into `<home>/team.sqlite` (rebuilt each time), or None when the domain has no tables."""
    sql = domain / "data" / "team.sql"
    if not sql.is_file():
        return None
    db_path = Path(home) / "team.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    db = sqlite3.connect(db_path)
    try:
        db.executescript(sql.read_text())
        db.commit()
    finally:
        db.close()
    return Connection(kind="sqlite", path=str(db_path), name="team")


def ingest(eng, domain: Path) -> list[dict]:
    """Ingest every reference input into `eng`; one summary per file or table."""
    runs = []
    for kind, f in file_steps(domain):
        runs.append({"file": f.name, "kind": kind, **eng.ingest_file(f, kind)})
    conn = team_db(domain, eng.cfg.home)
    if conn:
        for kind, spec in eng.schema.sources.items():
            if spec.format == "sql":
                runs.append({"file": f"db:{conn.name}/{kind}", "kind": kind, **eng.ingest_db(conn, kind)})
    return runs
