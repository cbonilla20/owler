"""Roadmap step 16: a versioned store format. Writers migrate, readers refuse what they do not know, snapshots carry
a manifest. Older stores and snapshots are simulated by removing what migrations add (a real v0.3.0 store and
snapshot were checked once by hand: decision 67)."""

import json

import duckdb
from typer.testing import CliRunner

from owler.cli import app
from owler.db import STORE_FORMAT

from conftest import DOMAIN, hermetic_cfg


def _cli(home, *args):
    return CliRunner().invoke(app, ["--home", str(home), "--domain", str(DOMAIN), "--json", *args])


def _make_format_0(db):
    con = duckdb.connect(str(db))
    con.execute("DELETE FROM meta WHERE key='store_format'")
    con.execute("UPDATE source SET doc_entity=NULL")     # DuckDB cannot drop a column other tables reference
    con.close()


def test_an_older_store_is_refused_by_readers_and_upgraded_by_migrate(golden_copy):
    before = json.loads(_cli(golden_copy, "contradictions").stdout)
    _make_format_0(golden_copy / "owler.db")
    r = _cli(golden_copy, "stats")
    assert r.exit_code == 3 and "owler migrate" in r.stdout
    m = json.loads(_cli(golden_copy, "migrate").stdout)
    assert m == {"store_format": {"before": 0, "after": STORE_FORMAT}, "migrated": True}
    assert json.loads(_cli(golden_copy, "migrate").stdout)["migrated"] is False
    assert json.loads(_cli(golden_copy, "contradictions").stdout) == before      # doc entities backfilled
    assert json.loads(_cli(golden_copy, "verify").stdout)["provenance_completeness"] == 1.0


def test_a_newer_store_is_refused_by_readers_and_writers(golden_copy):
    con = duckdb.connect(str(golden_copy / "owler.db"))
    con.execute("UPDATE meta SET value=? WHERE key='store_format'", (str(STORE_FORMAT + 1),))
    con.close()
    for cmd in (["stats"], ["migrate"]):
        r = _cli(golden_copy, *cmd)
        assert r.exit_code == 3 and "newer" in r.stdout, (cmd, r.stdout)


def test_snapshots_carry_a_manifest_and_older_ones_import(golden_store, tmp_path):
    snap = tmp_path / "snap"
    out = json.loads(_cli(golden_store, "export", "--out", str(snap)).stdout)
    man = json.loads((snap / "manifest.json").read_text())
    assert man == out["manifest"] and man["store_format"] == STORE_FORMAT and man["owler_version"]

    newer = tmp_path / "newer"
    newer.mkdir()
    for f in snap.iterdir():
        (newer / f.name).write_bytes(f.read_bytes())
    (newer / "manifest.json").write_text(json.dumps({**man, "store_format": STORE_FORMAT + 1}))
    hermetic_cfg(tmp_path / "h1")
    r = _cli(tmp_path / "h1", "import-parquet", str(newer))
    assert r.exit_code == 3 and "newer" in r.stdout

    # a snapshot from before the manifest and before source.doc_entity
    (snap / "manifest.json").unlink()
    con = duckdb.connect()
    for t, sql in (("source", "SELECT * EXCLUDE (doc_entity) FROM read_parquet(?)"),
                   ("meta", "SELECT * FROM read_parquet(?) WHERE key <> 'store_format'")):
        f = (snap / f"{t}.parquet").as_posix()
        con.execute(f"CREATE TABLE t AS {sql}", [f])
        con.execute(f"COPY t TO '{f}' (FORMAT PARQUET)")
        con.execute("DROP TABLE t")
    hermetic_cfg(tmp_path / "h2")
    r = json.loads(_cli(tmp_path / "h2", "import-parquet", str(snap)).stdout)
    assert r["store_format"] == {"snapshot": 0, "store": STORE_FORMAT}
    assert json.loads(_cli(tmp_path / "h2", "verify").stdout)["provenance_completeness"] == 1.0
    assert json.loads(_cli(tmp_path / "h2", "contradictions").stdout) == \
        json.loads(_cli(golden_store, "contradictions").stdout)
