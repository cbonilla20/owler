"""Files in an object store as sources (decision 112). Offline: a dict stands in for the bucket; the one test that
talks to a real S3-compatible service runs only when OWLER_TEST_S3_ENDPOINT is set (e.g. a local MinIO)."""

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from owler import blobs, connections, drift, media
from owler.agent import collect_prompts
from owler.cli import app
from owler.config import Config
from owler.connections import Connection
from owler.engine import Engine

OPS = Path(__file__).resolve().parents[1] / "examples" / "operations-mini"
PROFILE = """version: 1
connections:
  lake: {kind: s3, endpoint: "minio.test:9000", url_style: path, use_ssl: false, buckets: [notes],
         key_id_env: OWLER_T_KEY, secret_env: OWLER_T_SECRET}
  archive: {kind: s3, region: us-east-1, provider: credential_chain, buckets: [acme]}
  team: {kind: sqlite, path: /nowhere/team.sqlite}
"""


@pytest.fixture
def profile(tmp_path, monkeypatch):
    p = tmp_path / "connections.yaml"
    p.write_text(PROFILE)
    monkeypatch.setenv("OWLER_CONNECTIONS", str(p))
    monkeypatch.setenv("OWLER_T_KEY", "AKIA'x")
    monkeypatch.setenv("OWLER_T_SECRET", "s3cret")
    return p


@pytest.fixture
def bucket(monkeypatch):
    """A fake bucket: url -> bytes. `list_objects` honours a prefix and the pattern's suffix only."""
    objs = {f"s3://notes/ops/{f.name}": f.read_bytes() for f in sorted((OPS / "data").iterdir())}

    def list_objects(conn, url, pattern="*"):
        t = blobs.target(url, pattern)
        base, _, suffix = t.partition("*")
        return sorted(u for u in objs if u.startswith(base) and u.endswith(suffix.lstrip("*")))

    def read(conn, urls):
        return [blobs.Blob(u, objs[u], "2026-12-18 10:00:00+00", conn.name) for u in urls if u in objs]

    monkeypatch.setattr(blobs, "list_objects", list_objects)
    monkeypatch.setattr(blobs, "read", read)
    return objs


def test_s3_connections_validate_and_never_hold_keys():
    ok = Connection(kind="s3", endpoint="h:9000", key_id_env="K", secret_env="S", buckets=["b"], name="x")
    assert ok.describe() == "s3:h:9000 [b]"
    assert Connection(kind="s3", name="anon").describe() == "s3:aws"          # anonymous: public buckets
    for bad, msg in [({"key_id_env": "K"}, "together"), ({"dsn_env": "D"}, "no path or dsn_env"),
                     ({"provider": "credential_chain", "key_id_env": "K", "secret_env": "S"}, "credential_chain")]:
        with pytest.raises(ValueError, match=msg):
            Connection(kind="s3", **bad)
    with pytest.raises(ValueError, match="only kind s3"):
        Connection(kind="sqlite", path="x.db", buckets=["b"])
    with pytest.raises(ValueError, match="extra"):
        Connection(kind="s3", secret="plain text")                             # no field for a literal key
    with pytest.raises(ValueError, match="holds files, not tables"):
        connections.fetch(ok, "SELECT 1")


def test_a_url_finds_its_connection_by_bucket(profile, monkeypatch):
    assert blobs.resolve("s3://notes/docs/").name == "lake"
    assert blobs.resolve("s3://acme/x.md").name == "archive"
    assert blobs.resolve("s3://other/x", "lake").name == "lake"               # --connection wins
    with pytest.raises(ValueError, match="no s3 connection serves bucket 'other'"):
        blobs.resolve("s3://other/x")
    with pytest.raises(ValueError, match="kind sqlite, not s3"):
        blobs.resolve("s3://notes/x", "team")
    with pytest.raises(ValueError, match="no bucket"):
        blobs.split("s3:///x")
    profile.write_text("connections:\n  only: {kind: s3}\n")                  # one connection, no buckets: all of them
    assert blobs.resolve("s3://anything/x").name == "only"
    profile.write_text("connections:\n  a: {kind: s3, buckets: [b]}\n  c: {kind: s3, buckets: [b]}\n")
    with pytest.raises(ValueError, match="pick one with --connection"):
        blobs.resolve("s3://b/x")


def test_listing_targets_and_the_secret(profile, monkeypatch):
    assert blobs.target("s3://notes/docs/") == "s3://notes/docs/*"
    assert blobs.target("s3://notes/docs/", "**/*.md") == "s3://notes/docs/**/*.md"
    assert blobs.target("s3://notes") == "s3://notes/*"
    assert blobs.target("s3://notes/docs/*.md", "**") == "s3://notes/docs/*.md"   # wildcards in the URL win
    assert blobs.target("s3://notes/docs/a.md") == "s3://notes/docs/a.md"
    sql = blobs.secret_sql(blobs.resolve("s3://notes/"))
    assert "KEY_ID 'AKIA''x'" in sql and "SECRET 's3cret'" in sql             # quoted, the quote doubled
    assert "ENDPOINT 'minio.test:9000'" in sql and "URL_STYLE 'path'" in sql and "USE_SSL false" in sql
    assert "PROVIDER credential_chain" in blobs.secret_sql(blobs.resolve("s3://acme/"))
    monkeypatch.delenv("OWLER_T_SECRET")
    with pytest.raises(RuntimeError, match="OWLER_T_SECRET is not set"):
        blobs.secret_sql(blobs.resolve("s3://notes/"))


def _engine(tmp_path):
    cfg = Config.load(tmp_path / "home", OPS)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    return Engine(cfg, replay_only=True, decision=False)


def test_objects_ingest_reverify_and_drift(profile, bucket, tmp_path):
    eng = _engine(tmp_path)
    conn = blobs.resolve("s3://notes/ops/")
    [b] = blobs.read(conn, ["s3://notes/ops/roles.csv"])
    r = eng.ingest_blob(b, "roles")
    assert r["status"] == "ingested" and r["accepted"] > 0
    assert eng.ingest_blob(b, "roles")["status"] == "unchanged"
    src = eng.conn.execute("SELECT uri FROM source").fetchall()
    assert [s[0] for s in src] == ["s3://notes/ops/roles.csv"]
    res = drift.check(eng)["results"][0]
    assert res["status"] == "unchanged" and res["origin"]["type"] == "blob" and res["origin"]["connection"] == "lake"
    bucket["s3://notes/ops/roles.csv"] = b"role,performs,owns,can_access\n"
    assert drift.check(eng)["results"][0]["status"] == "changed"
    del bucket["s3://notes/ops/roles.csv"]
    assert drift.check(eng)["results"][0]["status"] == "gone"
    eng.close()


def test_cli_ingests_a_prefix_and_refuses_what_it_cannot_read(profile, bucket, tmp_path):
    from conftest import hermetic_cfg
    home = tmp_path / "home"
    hermetic_cfg(home, OPS)

    def run(*args):
        return CliRunner().invoke(app, ["--home", str(home), "--domain", str(OPS), "--json", "ingest", *args,
                                        "--replay-only", "--no-decision"])
    r = run("s3://notes/ops/", "--kind", "roles", "--glob", "roles*.csv")
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert [i["file"] for i in out["ingested"]] == ["s3://notes/ops/roles.csv"]
    assert out["ingested"][0]["status"] == "ingested"
    r = run("s3://notes/none/", "--kind", "roles")
    assert r.exit_code != 0 and "no objects match s3://notes/none/*" in r.output
    r = run("s3://other/x.csv", "--kind", "roles")
    assert r.exit_code != 0 and "no s3 connection serves bucket" in r.output
    r = run(str(OPS / "data" / "roles.csv"), "--kind", "roles", "--connection", "lake")
    assert r.exit_code != 0 and "--connection is for an s3:// PATH" in r.output


def test_the_agent_pre_pass_takes_objects(tmp_path):
    gold = OPS.parent / "software-gold50"
    (tmp_path / "models.yaml").write_text("version: 1\nengines:\n  agent: {kind: agent, model: test-agent}\n"
                                          "  h: {kind: hash, dim: 64}\nroles: {s1_extractor: agent, embedder: h}\n")
    cfg = Config(home=tmp_path / "store", domain=gold, models_file=str(tmp_path / "models.yaml"))
    cfg.apply_models()
    data = (gold / "data" / "adr" / "adr-0003-use-postgres.md").read_bytes()
    b = blobs.Blob("s3://notes/adr/adr-0003-use-postgres.md", data, None, "lake")
    prompts = collect_prompts(cfg, [b], "adr")
    assert prompts and all(p["model"] == "test-agent" for p in prompts)
    assert not cfg.db_path.exists()                      # the dry run never touches the real store


@pytest.mark.skipif(not os.environ.get("OWLER_TEST_S3_ENDPOINT"), reason="set OWLER_TEST_S3_ENDPOINT (and _KEY, "
                    "_SECRET, _BUCKET, _PREFIX holding a few objects) to test against a live S3-compatible service")
def test_live_service(tmp_path, monkeypatch):
    e = os.environ
    bucket, prefix = e["OWLER_TEST_S3_BUCKET"], e.get("OWLER_TEST_S3_PREFIX", "")
    conn = Connection(kind="s3", endpoint=e["OWLER_TEST_S3_ENDPOINT"], url_style="path", region="us-east-1",
                      use_ssl=e.get("OWLER_TEST_S3_SSL", "0") == "1", buckets=[bucket],
                      key_id_env="OWLER_TEST_S3_KEY", secret_env="OWLER_TEST_S3_SECRET", name="live")
    assert blobs.probe(conn) is None
    url = f"s3://{bucket}/{prefix}"
    urls = blobs.list_objects(conn, url, "**")
    assert urls and all(u.startswith(url) for u in urls)
    got = blobs.read(conn, urls)
    assert [b.url for b in got] == urls and all(b.last_modified for b in got)
    assert blobs.exists(conn, urls[0]) and not blobs.exists(conn, f"s3://{bucket}/owler-none-{os.getpid()}")
    assert blobs.list_objects(conn, urls[0]) == [urls[0]]
    monkeypatch.setenv("OWLER_TEST_S3_SECRET", "wrong")
    assert "403" in (blobs.probe(conn) or "")


def test_an_object_store_location_is_checked_when_a_connection_serves_it(profile, monkeypatch):
    from owler.locations import check_value
    monkeypatch.setattr(blobs, "exists", lambda conn, url: url.startswith("s3://notes/ops"))
    assert check_value("locatedInObjectStore", "s3://notes/ops/", {})["ok"] is True
    r = check_value("locatedInObjectStore", "s3://notes/gone/", {})
    assert r["ok"] is False and "on lake" in r["detail"]
    assert check_value("locatedInObjectStore", "s3://other/x", {})["ok"] is None     # no connection: listed only
    assert check_value("locatedInObjectStore", "the shared drive", {})["ok"] is None


def test_prefixes_for_routing():
    assert blobs.prefix("s3://notes/in/") == "s3://notes/in/"
    assert blobs.prefix("s3://notes/in") == "s3://notes/"
    assert blobs.prefix("s3://notes/in/**/*.pdf") == "s3://notes/in/"
    assert blobs.prefix("s3://notes/in/a*.md") == "s3://notes/in/"
    assert blobs.prefix("s3://notes") == "s3://notes/"
    assert blobs.prefix("s3://notes/in", ["s3://notes/in/a.md", "s3://notes/in/b/c.md"]) == "s3://notes/in/"
    assert blobs.prefix("s3://notes/in/a.md", ["s3://notes/in/a.md"]) == "s3://notes/in/"


def test_rendered_objects_route_by_key_render_and_hold_against_drift(tmp_path, monkeypatch):
    """Decision 111 meets 112: an Office file or an email in a bucket is routed by its key under the listed prefix
    (or by its bytes), rendered like a local file, and drift compares the original object."""
    from test_media import _facts, _store, make_docx, make_email, make_xlsx
    eng = _store(tmp_path)
    root = "s3://notes/in/"
    objs = {root + "owners/teams.xlsx": make_xlsx(), root + "glossary.docx": make_docx(),
            root + "cutover.eml": make_email(), root + "junk.dat": b"\x00"}
    got = [blobs.Blob(u, d, None, "lake") for u, d in objs.items()]
    by_kind, skipped = media.route_files(eng.schema, got, root)
    assert {k: [b.name for b in v] for k, v in by_kind.items()} == {
        "owners": ["teams.xlsx"], "glossary_doc": ["glossary.docx"], "mail": ["cutover.eml"]}
    assert skipped == [{"file": root + "junk.dat", "format": None, "reason": "unknown file type"}]
    out = {k: eng.ingest_blob(fs[0], k) for k, fs in by_kind.items()}
    assert out["owners"]["rendered"] == {"rows": {"Owners": 2}}
    assert ("Ledger", "ownedBy", "data") in _facts(eng)
    monkeypatch.setattr(blobs, "read", lambda conn, urls: [blobs.Blob(u, objs[u], None, "lake") for u in urls])
    monkeypatch.setattr(connections, "resolve", lambda ref: Connection(kind="s3", name=ref))
    r = drift.check(eng)
    assert {x["uri"]: x["status"] for x in r["results"]} == dict.fromkeys(list(objs)[:3], "unchanged")
    assert all(x["origin"]["converter"] for x in r["results"])
    eng.close()
