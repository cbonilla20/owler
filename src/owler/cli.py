"""owler CLI. Every command supports --json; exit codes: 0 ok, 1 error, 2 check failed, 3 dependency missing."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

import httpx
import typer

from . import query
from .categorizer import make_categorizer
from .config import Config
from .db import TABLES, DatabaseLocked
from .engine import Engine
from .evaluate import evaluate as run_eval
from .roles import auth_headers


from . import paths  # noqa: E402

ENV_FILES = paths.load_env()       # OWLER_* keys only; see paths.py for the search order

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Owler: evidence-grounded local ontology engine")
cache_app = typer.Typer(help="S1 record/replay cache")
app.add_typer(cache_app, name="cache")
from .review_cli import review_app  # noqa: E402  (review commands live in review_cli.py)
app.add_typer(review_app, name="review")

EXIT_OK, EXIT_ERR, EXIT_CHECK, EXIT_DEP = 0, 1, 2, 3


_OPEN: list = []


def close_all() -> None:
    while _OPEN:
        try:
            _OPEN.pop().close()
        except Exception:
            pass


class State:
    home: Path = Path(".owler")
    domain: Path | None = None
    json: bool = False


@app.callback()
def main(home: Path = typer.Option(Path(".owler"), "--home", envvar="OWLER_HOME", help="State directory"),
         domain: Path = typer.Option(None, "--domain", help="Domain dir (schema.yaml, mappers.py). Beats the domain "
                                     "saved by `init`; OWLER_DOMAIN is only a fallback for homes without one"),
         json_out: bool = typer.Option(False, "--json", help="Machine-readable output")):
    State.home, State.domain, State.json = home, domain, json_out


def emit(data, code: int = EXIT_OK):
    close_all()
    if State.json:
        print(json.dumps(data, ensure_ascii=False, default=str))
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    raise typer.Exit(code)


def fail(msg: str, code: int = EXIT_ERR):
    close_all()
    if State.json:
        print(json.dumps({"error": msg}))
    else:
        print(f"error: {msg}", file=sys.stderr)
    raise typer.Exit(code)


def default_domain() -> Path:
    """Domain when none is saved in the home: --domain, then OWLER_DOMAIN, then the reference dataset of a source
    checkout. Works from any folder; fails with a hint when nothing applies."""
    import os
    d = State.domain or (Path(os.environ["OWLER_DOMAIN"]) if os.environ.get("OWLER_DOMAIN") else paths.reference_domain())
    if d is None:
        fail("no domain: pass --domain DIR (a folder with schema.yaml and mappers.py) or set OWLER_DOMAIN")
    return d


def warn_limits(results: list[dict], cfg: Config) -> None:
    """Text the models did not see is reported on stderr (JSON output keeps the counters per file)."""
    tot = {k: sum(r.get(k, 0) for r in results) for k in
           ("s1_truncated_chunks", "s1_truncated_chars", "s1_windows_extra", "triage_truncated", "triage_truncated_chars")}
    if tot["s1_truncated_chunks"]:
        print(f"warning: {tot['s1_truncated_chunks']} chunk(s) longer than s1_max_chars={cfg.s1_max_chars} were cut "
              f"(s1_overflow=truncate); the extractor never saw {tot['s1_truncated_chars']} chars. "
              "Use `owler init --s1-overflow window` or raise --s1-max-chars.", file=sys.stderr)
    if tot["s1_windows_extra"]:
        print(f"note: long chunks were split into windows of {cfg.s1_max_chars} chars "
              f"({tot['s1_windows_extra']} extra model calls); nothing was dropped.", file=sys.stderr)
    if tot["triage_truncated"]:
        print(f"warning: triage read only the first triage_max_chars={cfg.triage_max_chars} chars of "
              f"{tot['triage_truncated']} record(s) ({tot['triage_truncated_chars']} chars unseen). "
              "Raise it with `owler init --triage-max-chars N`.", file=sys.stderr)


def load_cfg() -> Config:
    saved = (State.home / "config.json").exists()
    # precedence: --domain flag > domain saved by `owler init` > OWLER_DOMAIN > default
    cfg = Config.load(State.home, State.domain if saved else default_domain())
    if not (cfg.domain / "schema.yaml").exists():
        fail(f"no schema.yaml in domain dir {cfg.domain} (use --domain or `owler init --domain ...`)")
    return cfg


def engine(live=False, replay_only=False, decision=True, read_only=False) -> Engine:
    cfg = load_cfg()
    cat = make_categorizer(cfg) if (decision and not replay_only and cfg.categorizer_configured) else None
    try:
        eng = Engine(cfg, live=live, replay_only=replay_only, categorizer=cat, read_only=read_only, decision=decision)
        _OPEN.append(eng)   # closed by emit()/fail(): releases the DuckDB file lock when the command ends
        return eng
    except (DatabaseLocked, FileNotFoundError) as e:
        fail(str(e))
    except Exception as e:
        fail(f"cannot open engine: {type(e).__name__}: {e}")


def reader() -> Engine:
    return engine(decision=False, read_only=True)


DASHBOARD_HELP = ("After the write, refresh this dashboard page (same as `owler dashboard --if-needed --out PATH`). "
                  "Env OWLER_DASHBOARD sets it for every writing command")
DASHBOARD_OPT = typer.Option(None, "--dashboard", envvar="OWLER_DASHBOARD", help=DASHBOARD_HELP)


def post_dashboard(eng: Engine, path: Path | None) -> None:
    """Post-write hook (decision 63): rebuild the dashboard from the store the command just changed. Runs only after
    the write succeeded, in the same process (no second DuckDB opener), and reads only. A dashboard error never fails
    the write: it is reported on stderr."""
    if path is None:
        return
    from . import dashboard as dash
    try:
        r = dash.write(eng, Path(path), if_needed=True)
        print(f"dashboard: {r['written']}" + (" (unchanged)" if r["skipped"] else ""), file=sys.stderr)
    except Exception as e:
        print(f"warning: dashboard not refreshed: {type(e).__name__}: {e}", file=sys.stderr)


@app.command()
def init(domain: Path = typer.Option(..., "--domain"),
         embed_provider: str = typer.Option(None, help="Override the models profile: openai | hash"),
         embed_model: str = typer.Option(None), embed_dim: int = typer.Option(None),
         llm_model: str = typer.Option(None, help="Override the s1_extractor model from models.yaml"),
         llm_base_url: str = typer.Option(None),
         decision_model: str = typer.Option("", help="Folder of an in-process categorizer, or 'none' (default: the models profile)"),
         s1_max_chars: int = typer.Option(None, help="Chars of a chunk per S1 call (default 3500)"),
         s1_overflow: str = typer.Option(None, help="Longer chunks: window (default, nothing lost) | truncate"),
         triage_max_chars: int = typer.Option(None, help="Chars of a record the triage classifier reads (default 2000)")):
    """Create the state dir and config. Models come from models.yaml; flags here are explicit overrides.
    The LLM key comes from OWLER_LLM_KEY, never from disk."""
    cfg = Config.load(State.home, domain)
    cfg.domain = domain
    given = {"embed_provider": embed_provider, "embed_model": embed_model, "embed_dim": embed_dim,
             "llm_model": llm_model, "llm_base_url": llm_base_url}
    if embed_provider == "omlx":
        given["embed_provider"] = "openai"              # old name for the same OpenAI-compatible client
    for k, v in given.items():
        if v is not None:
            cfg.overrides[k] = v
    if decision_model == "none":
        cfg.overrides.update(decision_model=None, decision_kind="none")
    elif decision_model:                                # an in-process categorizer folder, outside the profile
        d = Path(decision_model).expanduser().resolve()
        cfg.overrides.update(decision_model=str(d), decision_name=d.name, decision_url=None,
                             decision_kind="mlx_classifier" if (d / "mlx_decision.py").exists() else "transformers_classifier")
    for k, v in {"s1_max_chars": s1_max_chars, "s1_overflow": s1_overflow, "triage_max_chars": triage_max_chars}.items():
        if v is not None:
            setattr(cfg, k, v)          # plain config fields: saved in config.json, not derived from models.yaml
    try:
        cfg.apply_models()              # validates the limits
    except ValueError as e:
        fail(str(e))
    cfg.save()
    eng = Engine(cfg)
    _OPEN.append(eng)
    emit({"home": str(cfg.home), "domain": str(domain), "schema_version": eng.schema.version,
          "classes": list(eng.schema.classes), "predicates": list(eng.schema.predicates),
          "sources": list(eng.schema.sources)})


@app.command()
def inspect(path: Path):
    """Profile a data directory so a coding agent can draft schema.yaml and mappers."""
    out = {"path": str(path), "files": {}}
    for f in sorted(p for p in path.rglob("*") if p.is_file())[:500]:
        info = {"bytes": f.stat().st_size}
        try:
            text = f.read_text(errors="strict")
        except Exception:
            out["files"][str(f.relative_to(path))] = {**info, "type": "binary"}
            continue
        suf = f.suffix.lower()
        if suf in (".json", ".jsonl"):
            try:
                rows = json.loads(text) if suf == ".json" else [json.loads(x) for x in text.splitlines() if x.strip()]
                if isinstance(rows, dict):
                    rows = [rows]
                info |= {"type": "json", "rows": len(rows), "keys": sorted({k for r in rows[:50] if isinstance(r, dict) for k in r}),
                         "sample": rows[0] if rows else None}
            except Exception as e:
                info |= {"type": "json?", "error": str(e)}
        elif suf in (".md", ".markdown"):
            info |= {"type": "markdown", "headings": [ln for ln in text.splitlines() if ln.startswith("#")][:8]}
        elif suf == ".csv":
            lines = text.splitlines()
            info |= {"type": "csv", "rows": max(0, len(lines) - 1), "header": lines[0] if lines else ""}
        else:
            info |= {"type": "text", "head": text[:200]}
        out["files"][str(f.relative_to(path))] = info
    emit(out)


@app.command()
def ingest(path: Path, kind: str = typer.Option(..., "--kind", help="Source kind from schema.yaml"),
           glob: str = typer.Option("*", help="Pattern when PATH is a directory"),
           live: bool = typer.Option(False, help="Bypass the S1 cache"),
           replay_only: bool = typer.Option(False, help="Fail on cache miss; never call a model"),
           no_decision: bool = typer.Option(False, help="Do not load the categorizer"),
           force: bool = False,
           report_to: Path = typer.Option(None, "--report", help="Write an ingestion report (markdown) for these files"),
           discover: bool = typer.Option(False, help="First run on new material: let the extractor name relations and "
                                                     "kinds the schema lacks; they go to review as schema_gap and the "
                                                     "report groups them into suggested schema additions"),
           dashboard_to: Path = DASHBOARD_OPT):
    """Ingest a file or directory under a frozen schema. Unknowns go to proposals, never to the schema."""
    eng = engine(live, replay_only, decision=not no_decision)
    files = sorted(p for p in path.glob(glob) if p.is_file()) if path.is_dir() else [path]
    results = []
    try:
        for f in files:
            results.append({"file": str(f), **eng.ingest_file(f, kind, force, discover)})
    except Exception as e:
        fail(f"{type(e).__name__}: {e}")
    warn_limits(results, eng.cfg)
    _ingest_report(eng, results, report_to)
    post_dashboard(eng, dashboard_to)
    emit({"ingested": results, "llm_calls": eng.llm.calls, "llm_cache_hits": eng.llm.hits})


@app.command("ingest-git")
def ingest_git(repo: Path, kind: str = "git_log", live: bool = False, replay_only: bool = False,
               no_decision: bool = False, force: bool = False,
               report_to: Path = typer.Option(None, "--report", help="Write an ingestion report (markdown) for this log"),
               dashboard_to: Path = DASHBOARD_OPT):
    """Ingest a git repository's commit log."""
    eng = engine(live, replay_only, decision=not no_decision)
    try:
        result = eng.ingest_git(repo, kind, force)
    except Exception as e:
        fail(f"{type(e).__name__}: {e}")
    warn_limits([result], eng.cfg)
    _ingest_report(eng, [result], report_to)
    post_dashboard(eng, dashboard_to)
    emit(result)


@app.command()
def search(text: str, cls: str = typer.Option(None, "--class"), k: int = 5):
    emit(query.search(reader(), text, cls, k))


@app.command()
def entity(ref: str, cls: str = typer.Option(None, "--class"), as_of: str = typer.Option(None, help="ISO time")):
    r = query.entity_view(reader(), ref, cls, as_of)
    emit(r, EXIT_ERR if "error" in r else EXIT_OK)


@app.command()
def evidence(assertion_id: str):
    r = query.evidence(reader(), assertion_id)
    emit(r, EXIT_ERR if "error" in r else EXIT_OK)


@app.command()
def sparql(query_text: str, as_of: str = typer.Option(None), limit: int = 200):
    eng = reader()
    try:
        result = query.sparql(eng, query_text, as_of, limit)
    except Exception as e:
        fail(f"sparql: {e}")
    emit(result)


@app.command()
def cq(file: Path = typer.Option(None)):
    """Run the competency questions. Exit 2 if any fail."""
    r = query.run_cqs(reader(), file)
    emit(r, EXIT_OK if r["passed"] == r["total"] and r["total"] else EXIT_CHECK)


@app.command()
def proposals(kind: str = typer.Option(None), status: str = "pending", limit: int = 100):
    emit(query.proposals(reader(), status, kind, limit))


@app.command()
def verify():
    """Re-read every source and re-check every evidence quote. Exit 2 if provenance is incomplete."""
    r = query.verify(reader())
    emit(r, EXIT_OK if r["provenance_completeness"] == 1.0 else EXIT_CHECK)


@app.command()
def report(source: list[str] = typer.Option(None, "--source", help="Only sources whose URI contains this (repeatable)"),
           out: Path = typer.Option(None, "--out", help="Also write the markdown report to this file"),
           examples: int = typer.Option(5, help="Examples shown per refusal reason")):
    """What the store accepted and refused, and why: S1 facts with quotes, refusals by reason, hints. Read-only."""
    from . import report as rep
    r = rep.build(reader(), examples, source or None)
    md = rep.to_markdown(r)
    if out:
        out.write_text(md)
        r["written"] = str(out)
    if State.json:
        emit(r)
    close_all()
    print(md)


def _ingest_report(eng: Engine, results: list[dict], path: Path | None) -> None:
    if path is None:
        return
    from . import report as rep
    ids = [r["source_id"] for r in results if r.get("source_id")]
    path.write_text(rep.to_markdown(rep.build(eng, source_ids=ids)))
    print(f"report: {path}", file=sys.stderr)


@app.command("check-graph")
def check_graph(limit: int = 200,
                if_needed: bool = typer.Option(False, "--if-needed",
                                               help="Skip when no schema edit or accepted review happened since the "
                                                    "last check (for schedules); the exit code repeats the last result")):
    """Full-graph SHACL pass (gate shapes + required predicates). Exit 2 on any violation. Read-only on the store;
    the result is saved next to it (graph-check.json) and shown by `owler stats`."""
    r = query.graph_check(reader(), limit, if_needed)
    emit(r, EXIT_OK if r["conforms"] else EXIT_CHECK)


@app.command()
def contradictions(limit: int = 200):
    """Facts another document denies, facts only a replaced document states, and one-value predicates with two
    values, each with its quotes (decision 60). Exit 2 when any is found. Read-only."""
    from . import contradictions as con
    r = con.find(reader(), limit)
    emit(r, EXIT_OK if not r["contradictions"] else EXIT_CHECK)


@app.command()
def stats():
    emit(query.stats(reader()))


@app.command()
def dashboard(out: Path = typer.Option(None, "--out", help="HTML file to write (default: owler-dashboard.html in the "
                                       "current folder; never inside the store)"),
              checks: bool = typer.Option(True, "--checks/--no-checks",
                                          help="Run the full SHACL check, contradictions and CQs (slower on big stores)"),
              if_needed: bool = typer.Option(False, "--if-needed",
                                             help="Skip when OUT already shows this exact store state (for schedules "
                                                  "and loops; the page carries a fingerprint of what it shows)"),
              open_browser: bool = typer.Option(False, "--open", help="Open the page in the default browser"),
              limit: int = typer.Option(2000, help="Refused candidates, violations and contradictions kept per list")):
    """One self-contained HTML page to check a built ontology (decision 62): schema map, entity graph with every
    fact's verified quote, refusals and proposals, SHACL, contradictions, CQs and computed insights. Read-only:
    opens the store read-only, saves no check result, needs no model server."""
    from . import dashboard as dash
    out = out or Path("owler-dashboard.html")
    r = dash.write(reader(), out, checks=checks, limit=limit, if_needed=if_needed)
    if open_browser:
        import webbrowser
        webbrowser.open(out.resolve().as_uri())
    emit(r)


@app.command()
def export(out: Path = typer.Option(None, help="File (nquads) or directory (parquet)"),
           fmt: str = typer.Option("parquet", "--format", help="parquet | nquads"),
           blobs: bool = typer.Option(True, help="Include raw source blobs in the parquet snapshot")):
    """Parquet snapshot (one file per table + blobs) or N-Quads of the accepted graph."""
    eng = reader()
    if fmt == "nquads":
        out = out or Path("export.nq")
        emit({"written": str(out), "assertions": query.export_nquads(eng, out)})
    if fmt != "parquet":
        fail("format must be parquet or nquads")
    out = out or Path("export-parquet")
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for t in TABLES:
        eng.conn.execute(f"COPY (SELECT * FROM {t}) TO '{(out / (t + '.parquet')).as_posix()}' (FORMAT PARQUET)")
        counts[t] = eng.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    if blobs:
        import duckdb

        from .sources import cas_get
        m = duckdb.connect()
        m.execute("CREATE TABLE blobs(sha256 TEXT, data BLOB)")
        for r in eng.conn.execute("SELECT DISTINCT sha256 FROM source").fetchall():
            m.execute("INSERT INTO blobs VALUES(?,?)", (r["sha256"], cas_get(eng.cfg, r["sha256"])))
        m.execute(f"COPY blobs TO '{(out / 'blobs.parquet').as_posix()}' (FORMAT PARQUET)")
        counts["blobs"] = m.execute("SELECT count(*) FROM blobs").fetchone()[0]
    emit({"written": str(out), "rows": counts})


@app.command("import-parquet")
def import_parquet(directory: Path):
    """Load a parquet snapshot into an empty store (restores raw blobs too)."""
    import duckdb

    from .sources import cas_put, sha256
    eng = engine(decision=False)
    if eng.conn.execute("SELECT count(*) FROM entity").fetchone()[0] or eng.conn.execute("SELECT count(*) FROM source").fetchone()[0]:
        fail("target store is not empty; use a fresh --home")
    meta = {r["key"]: r["value"] for r in eng.conn.execute("SELECT * FROM read_parquet(?)", ((directory / "meta.parquet").as_posix(),))}
    if int(meta.get("embed_dim", eng.embedder.dim)) != eng.embedder.dim:
        fail(f"snapshot embed_dim={meta['embed_dim']} but config embed_dim={eng.embedder.dim}")
    counts = {}
    eng.conn.execute("BEGIN TRANSACTION")
    try:
        for t in TABLES:
            if t == "meta":
                continue
            f = (directory / f"{t}.parquet").as_posix()
            eng.conn.execute(f"INSERT INTO {t} BY NAME SELECT * FROM read_parquet(?)", (f,))
            counts[t] = eng.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        eng.conn.execute("COMMIT")
    except Exception as e:
        eng.conn.execute("ROLLBACK")
        fail(f"import failed: {type(e).__name__}: {e}")
    bf = directory / "blobs.parquet"
    if bf.exists():
        m = duckdb.connect()
        n = 0
        for sha, data in m.execute("SELECT sha256, data FROM read_parquet(?)", [bf.as_posix()]).fetchall():
            if sha256(bytes(data)) != sha:
                fail(f"blob {sha[:12]} does not match its hash")
            cas_put(eng.cfg, bytes(data))
            n += 1
        counts["blobs"] = n
    emit({"imported": counts})


@app.command()
def sql(query_text: str, limit: int = 100):
    """Read-only SQL over the store (tables: entity, assertion, evidence, chunk, source, alias, proposal, ...)."""
    eng = reader()
    try:
        stmts = eng.conn.con.extract_statements(query_text)
        if len(stmts) != 1 or "SELECT" not in str(stmts[0].type).upper():
            raise ValueError("only a single SELECT statement is allowed")
        eng.conn.execute("SET enable_external_access=false")      # no read_csv('/etc/..'), COPY, ATTACH, INSTALL
        rows = eng.conn.execute(query_text).fetchall()[:limit]
    except Exception as e:
        fail(f"sql: {e}")
    emit({"rows": [dict(r) for r in rows], "count": len(rows)})


@app.command("eval")
def eval_cmd(gold: Path = typer.Option(None, help="gold.yaml; default <domain>/gold.yaml")):
    eng = reader()
    r = run_eval(eng, gold or eng.cfg.domain / "gold.yaml")
    emit(r, EXIT_OK if r["passed"] else EXIT_CHECK)


@app.command()
def mcp(allow_review: bool = typer.Option(False, help="Also expose accept/reject tools (opens the store read-write)")):
    """Serve the MCP tools over stdio (for Claude Code or any MCP client). Read-only unless --allow-review."""
    from .mcp_server import build_server
    build_server(engine(decision=False) if allow_review else reader(), allow_review=allow_review).run()


@app.command()
def doctor():
    """Check the local stack: schema, DuckDB, model server, embeddings, categorizer."""
    checks = []

    def chk(name, fn, required=True):
        try:
            checks.append({"check": name, "ok": True, "detail": fn(), "required": required})
        except typer.Exit:
            raise
        except Exception as e:
            checks.append({"check": name, "ok": False, "detail": f"{type(e).__name__}: {e}", "required": required})

    import os

    from .roles import find_models_file
    from .schema import load_schema
    saved = (State.home / "config.json").exists()
    dom = State.domain or (None if saved else (Path(os.environ["OWLER_DOMAIN"]) if os.environ.get("OWLER_DOMAIN")
                                               else paths.reference_domain()))
    cfg = Config.load(State.home, dom)
    chk("config_files", lambda: (f"home={cfg.home.resolve()} domain={cfg.domain.resolve()}; user config dir "
                                 f"{paths.config_dir()}; .env read: {ENV_FILES or 'none'}; "
                                 f"models profile: {cfg.models_file or find_models_file() or 'none (offline mode)'}"), required=False)
    chk("domain_schema", lambda: f"{len(load_schema(cfg.domain / 'schema.yaml').classes)} classes in {cfg.domain}/schema.yaml")
    chk("duckdb", lambda: __import__("duckdb").__version__)

    def roles():
        from .roles import find_models_file, is_loopback
        src = (Path(cfg.models_file) if cfg.models_file else None) or find_models_file()
        if src is None:
            return ("no models profile: offline mode (hash embeddings, no categorizer, S1 from recorded answers only). "
                    "Copy one from profiles/ to ~/.config/owler/models.yaml or set OWLER_MODELS")
        urls = {u for u in (cfg.llm_base_url, cfg.discover_base_url, cfg.embed_base_url, cfg.decision_url) if u}
        remote = sorted(u for u in urls if not is_loopback(u))
        if remote:
            raise RuntimeError(f"non-local model endpoints (traffic leaves this machine): {remote}")
        cat = "none" if not cfg.categorizer_configured else f"{cfg.decision_name} ({cfg.decision_kind})"
        tk = f", {cfg.llm_template_kwargs}" if cfg.llm_template_kwargs else ""
        return (f"{src}: s1_extractor={cfg.llm_model or 'none'} ({cfg.llm_json}{tk}), "
                f"s1_discoverer={cfg.discover_model or 'same as s1_extractor'}, "
                f"embedder={cfg.embed_model if cfg.embed_provider == 'openai' else 'hash'}, "
                f"categorizer={cat}, support_min={cfg.support_min}, triage_min={cfg.triage_min}; all endpoints are loopback")

    chk("model_roles", roles, required=False)
    needs = {}                                               # key env var -> roles that use it
    for env, role, used in ((cfg.llm_key_env, "s1_extractor", bool(cfg.llm_base_url)),
                            (cfg.embed_key_env, "embedder", cfg.embed_provider == "openai"),
                            (cfg.decision_key_env, "categorizer", cfg.decision_kind == "http_systemone")):
        if used:
            needs.setdefault(env or "OWLER_LLM_KEY", []).append(role)
    for env, rs in needs.items():
        chk(f"key {env}", lambda env=env, rs=rs: f"set (used by {', '.join(rs)})" if cfg.key(env) else
            (_ for _ in ()).throw(RuntimeError(f"{env} not set (used by {', '.join(rs)}): put it in "
                                               f"{paths.config_dir() / '.env'} (see .env.example) or export it")),
            required=False)

    def models():
        ids = set()
        for url, env in {(cfg.llm_base_url, cfg.llm_key_env), (cfg.embed_base_url, cfg.embed_key_env)}:
            if not url:
                continue
            r = httpx.get(url + "/models", headers=auth_headers(cfg.key(env), url), timeout=5)
            r.raise_for_status()
            ids |= {m["id"] for m in r.json()["data"]}
        want = [m for m in (cfg.llm_model, cfg.embed_model if cfg.embed_provider == "openai" else None) if m]
        missing = [m for m in want if m not in ids]
        if missing:
            raise RuntimeError(f"{missing} not served; served: {sorted(ids)}")
        return f"{', '.join(want)} served"

    if cfg.llm_base_url or cfg.embed_provider == "openai":
        chk("model_server", models)

    def emb():
        from .embed import make_embedder
        v = make_embedder(cfg).embed(["ping"])[0]
        if len(v) != cfg.embed_dim:
            raise RuntimeError(f"embedding dim {len(v)} != configured {cfg.embed_dim}")
        return f"{cfg.embed_model}: dim {len(v)}"

    if cfg.embed_provider == "openai":
        chk("embeddings", emb)

    def chat():
        r = httpx.post(cfg.llm_base_url + "/chat/completions", headers=auth_headers(cfg.llm_key, cfg.llm_base_url),
                       timeout=60, json={"model": cfg.llm_model, "temperature": 0, "max_tokens": 8,
                                         "messages": [{"role": "user", "content": "Reply with OK"}]})
        r.raise_for_status()
        return f"{cfg.llm_model} answered"

    if cfg.llm_base_url:
        chk("llm_chat", chat)

    def categorizer():
        from .categorizer import model_files_problem
        if cfg.decision_kind == "http_systemone":
            from .categorizer import HTTPSystemOneCategorizer
            a = HTTPSystemOneCategorizer(cfg.decision_url, cfg.decision_name, cfg.key(cfg.decision_key_env), timeout=60) \
                .decide("The sky is blue.", {"q": {"type": "noul", "instructions": "Does the text say the sky is blue?"}})
            return f"{cfg.decision_name} at {cfg.decision_url} answered (P(yes)={float(a['q']['noul']):.2f})"
        problem = model_files_problem(cfg.decision_model, cfg.decision_kind)
        if problem:
            raise RuntimeError(problem)
        import importlib.util
        mods = ["torch", "transformers"] + (["mlx", "mlx_lm"] if cfg.decision_kind == "mlx_classifier" else [])
        missing = [m for m in mods if importlib.util.find_spec(m) is None]
        if missing:
            extra = "mlx" if cfg.decision_kind == "mlx_classifier" else "torch"
            raise RuntimeError(f"{', '.join(missing)} missing: uv sync --extra {extra}")
        return f"{cfg.decision_model} ({cfg.decision_kind}, in-process)"

    if cfg.categorizer_configured:
        chk("categorizer", categorizer, required=False)
    else:
        chk("categorizer", lambda: "not configured (categorizer steps will be skipped)", required=False)
    bad = [c for c in checks if c["required"] and not c["ok"]]
    if State.json:
        emit({"ok": not bad, "checks": checks}, EXIT_OK if not bad else EXIT_DEP)
    for c in checks:
        mark = "ok  " if c["ok"] else ("FAIL" if c["required"] else "warn")
        print(f"[{mark}] {c['check']}: {c['detail']}")
    close_all()
    print("\nALL REQUIRED CHECKS PASSED" if not bad else "\nFIX THE FAILED CHECKS ABOVE")
    raise typer.Exit(EXIT_OK if not bad else EXIT_DEP)


@app.command()
def demo(offline: bool = typer.Option(False, help="Hash embeddings + recorded model answers only (no servers)"),
         live: bool = typer.Option(False, help="Ignore recorded model answers; call the models"),
         no_decision: bool = typer.Option(False, help="Skip the categorizer"),
         dashboard_to: Path = DASHBOARD_OPT):
    """One command: build a fresh store from the example fixtures and show what it knows."""
    domain = default_domain()
    home = State.home / "demo"
    shutil.rmtree(home, ignore_errors=True)
    pinned = recorded_profile(domain) if offline else None   # replay keys match on any machine
    cfg = Config(home=home, domain=domain, models_file=str(pinned) if pinned else None)
    if offline:
        cfg.override(embed_provider="hash", embed_dim=256)
    cfg.save()
    cat = None if (offline or no_decision or not cfg.categorizer_configured) else make_categorizer(cfg)
    try:
        eng = Engine(cfg, live=live, replay_only=offline, categorizer=cat, decision=not no_decision)
        _OPEN.append(eng)
        cache_file = domain / "s1_cache.jsonl"
        if cache_file.exists() and not live:
            for line in cache_file.read_text().splitlines():
                d = json.loads(line)
                eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
        data = domain / "data"
        runs = []
        for kind, f in [("github_issues", data / "issues.json"), ("git_log", data / "git_log.txt")] + \
                [("adr", p) for p in sorted((data / "adr").glob("*.md"))]:
            r = eng.ingest_file(f, kind)
            runs.append({"file": f.name, "accepted": r.get("accepted", 0), "quarantined": r.get("quarantined", 0),
                         "seconds": r.get("seconds"), **{k: v for k, v in r.items() if "truncated" in k or "windows" in k}})
        warn_limits(runs, cfg)
        res = run_eval(eng, domain / "gold.yaml")
        adr7 = query.entity_view(eng, "ADR-7", "Decision")
        out = {"home": str(home), "runs": runs, "stats": query.stats(eng), "eval": res,
               "adr7": [(o["predicate"], (o["object"].get("key") or o["object"].get("label")) if isinstance(o["object"], dict) else o["object"],
                         (o["evidence"][0]["quote"][:60] if o["evidence"] else None)) for o in adr7.get("outgoing", [])]}
    except Exception as e:
        fail(f"demo: {type(e).__name__}: {e}", EXIT_DEP)
    post_dashboard(eng, dashboard_to)
    if State.json:
        emit(out, EXIT_OK if res["passed"] else EXIT_CHECK)
    print(f"Built store at {home}/owler.db from {domain}/data\n")
    for r in runs:
        print(f"  ingested {r['file']:<28} accepted={r['accepted']:<3} quarantined={r['quarantined']:<2} {r['seconds']}s")
    st = out["stats"]
    print(f"\nStore: {st['entities']} entities, {st['assertions']} assertions {st['by_origin']}, "
          f"{st['proposals_pending']} proposals pending")
    print("\nADR-7 (every line cites a verbatim quote from the source):")
    for p, o, q in out["adr7"]:
        print(f"  ADR-7 --{p}--> {o}    [{q!r}]")
    e = res
    print(f"\nChecks: provenance {e['provenance_completeness']:.0%} | competency questions {e['cq_coverage']:.0%} "
          f"(failed: {', '.join(e['cq_failed']) or 'none'}) | S0 recall {e['s0_recall']} | S1 precision {e['s1_precision']} "
          f"recall {e['s1_recall']} | categorizer AUC {e['categorizer_auc']} | triage {e['triage_accuracy']}")
    print("Threshold failures:", e["threshold_failures"] or "none")
    close_all()
    print(f"\nTry next:  uv run owler --home {home} entity ADR-7   |   ... search 'which storage did we choose'   |   ... sql 'select * from assertion limit 5'")
    raise typer.Exit(EXIT_OK if res["passed"] else EXIT_CHECK)


@cache_app.command("export")
def cache_export(file: Path):
    eng = reader()
    rows = eng.conn.execute("SELECT key, response FROM llm_cache ORDER BY key").fetchall()
    file.write_text("".join(json.dumps({"key": r["key"], "response": r["response"]}) + "\n" for r in rows))
    emit({"written": str(file), "entries": len(rows)})


@cache_app.command("import")
def cache_import(file: Path):
    eng = engine(decision=False)
    n = 0
    for line in file.read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
            n += 1
    emit({"imported": n})


RECORDED_PROFILE = "recorded-with.yaml"


def recorded_profile(domain: Path) -> Path | None:
    """The models profile a dataset's `s1_cache.jsonl` was recorded with (cache keys include model names)."""
    p = Path(domain) / RECORDED_PROFILE
    return p if p.exists() else None


def write_recorded_profile(cfg: Config, domain: Path) -> None:
    """Record which models answered, so replay uses the same names on any machine. No secrets, no server needed."""
    import yaml
    engines, roles = {"hash_embed": {"kind": "hash", "dim": cfg.embed_dim}}, {"embedder": "hash_embed"}
    if cfg.llm_model:
        engines["s1"] = {"kind": "openai_chat", "base_url": cfg.llm_base_url, "model": cfg.llm_model, "json_mode": cfg.llm_json}
        if cfg.llm_template_kwargs:
            engines["s1"]["chat_template_kwargs"] = cfg.llm_template_kwargs
        roles["s1_extractor"] = "s1"
    if cfg.categorizer_configured:
        c = {"kind": cfg.decision_kind, "model": cfg.decision_name}
        c.update({"base_url": cfg.decision_url} if cfg.decision_kind == "http_systemone" else {"path": cfg.decision_model})
        engines["categorizer"], roles["categorizer"] = c, "categorizer"
    head = ("# Models that recorded s1_cache.jsonl (written by `owler smoke --record`). Replay (tests, smoke, demo --offline)\n"
            "# loads this profile so cache keys match on any machine; no server is contacted.\n")
    (Path(domain) / RECORDED_PROFILE).write_text(head + yaml.safe_dump(
        {"version": 1, "engines": engines, "roles": roles}, sort_keys=False))


@app.command()
def smoke(domain: Path = typer.Option(None, "--domain", help="Default: --domain before the command, OWLER_DOMAIN, "
                                                      "or the reference dataset of a source checkout"),
          record: bool = typer.Option(False, help="Run live (models required) and rewrite the cache file"),
          keep: bool = False):
    """Hermetic end-to-end check: fixtures -> ingest (recorded S1) -> verify -> CQs -> eval. Offline."""
    domain = domain or default_domain()
    tmp = Path(tempfile.mkdtemp(prefix="owler-smoke-"))
    pinned = None if record else recorded_profile(domain)   # replay with the models that recorded the cache
    cfg = Config(home=tmp, domain=domain, embed_provider="hash", embed_dim=256,
                 models_file=str(pinned) if pinned else None)
    cache_file = domain / "s1_cache.jsonl"
    data = domain / "data"
    try:
        cat = make_categorizer(cfg) if record else None
        eng = Engine(cfg, live=record, replay_only=not record, categorizer=cat)
        _OPEN.append(eng)
        if not record:
            if not cache_file.exists():
                fail(f"missing {cache_file}; run `owler smoke --record` once with the models running", EXIT_DEP)
            for line in cache_file.read_text().splitlines():
                d = json.loads(line)
                eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (d["key"], d["response"]))
        steps = [("github_issues", data / "issues.json"), ("git_log", data / "git_log.txt")] + \
                [("adr", f) for f in sorted((data / "adr").glob("*.md"))]
        for kind, f in steps:
            eng.ingest_file(f, kind)
        if record:
            rows = eng.conn.execute("SELECT key, response FROM llm_cache ORDER BY key").fetchall()
            cache_file.write_text("".join(json.dumps({"key": r["key"], "response": r["response"]}) + "\n" for r in rows))
            write_recorded_profile(cfg, domain)
        res = run_eval(eng, domain / "gold.yaml")
        res["stats"] = query.stats(eng)
        emit(res, EXIT_OK if res["passed"] else EXIT_CHECK)
    except typer.Exit:
        raise
    except Exception as e:
        fail(f"smoke: {type(e).__name__}: {e}")
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    app()
