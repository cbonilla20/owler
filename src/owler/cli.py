"""owler CLI. Every command supports --json; exit codes: 0 ok, 1 error, 2 check failed, 3 dependency missing."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import typer

from . import (
    connections,
    paths,
    query,
    reference,
)
from .categorizer import make_categorizer
from .config import Config
from .db import STORE_FORMAT, TABLES, DatabaseLocked, StoreFormatError, migrate
from .engine import Engine
from .evaluate import evaluate as run_eval
from .roles import recorded_profile, write_recorded_profile
from .store import Store

ENV_FILES = paths.load_env()       # OWLER_* keys only; see paths.py for the search order

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Owler: evidence-grounded local ontology engine")
cache_app = typer.Typer(help="S1 record/replay cache")
app.add_typer(cache_app, name="cache")
agent_app = typer.Typer(help="Extraction by a coding agent: engine kind `agent` (decision 74)")
app.add_typer(agent_app, name="agent")
categorizer_app = typer.Typer(help="The optional categorizer: status, setup for this machine or a remote server, stop (decisions 82, 104)")
app.add_typer(categorizer_app, name="categorizer")
connections_app = typer.Typer(help="Database connections for `format: sql` sources (decision 81)")
app.add_typer(connections_app, name="connections")
questions_app = typer.Typer(help="Agent question battery: run it and score it (decision 94)")
app.add_typer(questions_app, name="questions")
map_app = typer.Typer(help="Draft `map:` blocks from a semantic-layer model (decision 93)")
app.add_typer(map_app, name="map")
profile_app = typer.Typer(help="Models profiles: list them, install one as your models.yaml or one ontology's (--store)")
app.add_typer(profile_app, name="profile")
workspace_app = typer.Typer(help="The workspace: one ontology per folder under ~/.owler (decision 108)")
app.add_typer(workspace_app, name="workspace")
from .review_cli import review_app  # noqa: E402  (review commands live in review_cli.py)

app.add_typer(review_app, name="review")

EXIT_OK, EXIT_ERR, EXIT_CHECK, EXIT_DEP = 0, 1, 2, 3


_OPEN: list = []


def close_all() -> None:
    while _OPEN:
        try:
            _OPEN.pop().close()
        except Exception:  # noqa: BLE001, S110 - closing at exit; nothing useful to report
            pass


class State:
    home: Path = Path(".owler")
    home_from: str = "default"     # "home" (--home / OWLER_HOME) | "workspace" (-w NAME) | "default" (decision 108)
    domain: Path | None = None
    json: bool = False


def _print_version(value: bool) -> None:
    if value:
        from . import __version__
        from .db import STORE_FORMAT
        print(f"owler {__version__} (store format {STORE_FORMAT})")
        raise typer.Exit(EXIT_OK)


@app.callback()
def main(home: Path = typer.Option(None, "--home", envvar="OWLER_HOME",
                                   help="Store directory (any folder). Beats -w; default: the workspace's `default`"),
         workspace: str = typer.Option(None, "--workspace", "-w",
                                       help="Ontology NAME in the workspace: ~/.owler/NAME (OWLER_WORKSPACE moves it)"),
         domain: Path = typer.Option(None, "--domain", help="Domain dir (schema.yaml, mappers.py). Beats the domain "
                                     "saved by `init`; OWLER_DOMAIN is only a fallback for homes without one"),
         json_out: bool = typer.Option(False, "--json", help="Machine-readable output"),
         version: bool = typer.Option(False, "--version", is_eager=True, callback=_print_version,
                                      help="Print the Owler version and the store format it reads, then exit")):
    from . import workspace as ws
    try:
        State.home = home if home is not None else ws.home_of(workspace or paths.DEFAULT_ONTOLOGY)
    except ws.WorkspaceError as e:
        fail(str(e))
    State.home_from = "home" if home is not None else ("workspace" if workspace else "default")
    State.domain, State.json = domain, json_out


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


def _opened(make, what: str):
    try:
        obj = make()
        _OPEN.append(obj)   # closed by emit()/fail(): releases the DuckDB file lock when the command ends
        return obj
    except (DatabaseLocked, FileNotFoundError) as e:
        fail(str(e))
    except StoreFormatError as e:
        fail(str(e), EXIT_DEP)
    except Exception as e:  # noqa: BLE001 - reported as a clean CLI error with its type
        fail(f"cannot open {what}: {type(e).__name__}: {e}")


def engine(live=False, replay_only=False, decision=True) -> Engine:
    """The write path (loads the domain's mappers)."""
    cfg = load_cfg()
    cat = make_categorizer(cfg) if (decision and not replay_only and cfg.categorizer_configured) else None
    return _opened(lambda: Engine(cfg, live=live, replay_only=replay_only, categorizer=cat, decision=decision), "engine")


def reader() -> Store:
    """A read-only store: no mappers, no models, no write lock."""
    cfg = load_cfg()
    return _opened(lambda: Store(cfg, read_only=True), "store")


DASHBOARD_HELP = ("After the write, refresh this dashboard page (same as `owler dashboard --if-needed --out PATH`). "
                  "Env OWLER_DASHBOARD sets it for every writing command")
DASHBOARD_OPT = typer.Option(None, "--dashboard", envvar="OWLER_DASHBOARD", help=DASHBOARD_HELP)


def dashboard_hook(path: Path | str):
    """Post-write hook (decision 63): rebuild the dashboard from the store that was just changed. Runs only after a
    write succeeded, in the same process (no second DuckDB opener), and reads only. A dashboard error never fails
    the write: it is reported on stderr. Attach it as `store.after_write`; review decisions call it themselves."""
    def refresh(st: Store) -> None:
        from . import dashboard as dash
        try:
            mode = dash.page_checks(Path(path))         # keep the page's mode: a --no-checks page stays fast
            r = dash.write(st, Path(path), checks=mode is not False, if_needed=True)
            print(f"dashboard: {r['written']}" + (" (unchanged)" if r["skipped"] else ""), file=sys.stderr)
        except Exception as e:  # noqa: BLE001 - a dashboard problem must never fail the write
            print(f"warning: dashboard not refreshed: {type(e).__name__}: {e}", file=sys.stderr)
    return refresh


def post_dashboard(eng: Store, path: Path | None) -> None:
    """Refresh once after a command's writes (ingest, demo)."""
    if path is not None:
        dashboard_hook(path)(eng)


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
        except (OSError, UnicodeDecodeError):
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
            except Exception as e:  # noqa: BLE001 - inspect reports any parse problem as data, never fails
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
def ingest(path: str = typer.Argument(..., help="A file, a directory, or s3://BUCKET/PREFIX/ (an object, a prefix "
                                                 "or a URL with wildcards) on an `s3` connection"),
           kind: str = typer.Option(None, "--kind", help="Source kind from schema.yaml (default: the "
                                    "schema's route: globs, then the file type; decision 111)"),
           glob: str = typer.Option("*", help="Pattern when PATH is a directory or a bucket prefix ('**/*.md' "
                                              "for every level)"),
           connection: str = typer.Option(None, "--connection", help="The `s3` connection for an s3:// PATH "
                                                                     "(default: the one listing its bucket)"),
           live: bool = typer.Option(False, help="Bypass the S1 cache"),
           replay_only: bool = typer.Option(False, help="Fail on cache miss; never call a model"),
           no_decision: bool = typer.Option(False, help="Do not load the categorizer"),
           force: bool = False,
           report_to: Path = typer.Option(None, "--report", help="Write an ingestion report (markdown) for these files"),
           discover: bool = typer.Option(False, help="First run on new material: let the extractor name relations and "
                                                     "kinds the schema lacks; they go to review as schema_gap and the "
                                                     "report groups them into suggested schema additions"),
           consolidate: bool = typer.Option(False, "--consolidate", help="Afterwards, run `owler consolidate "
                                            "--apply` (name rules first, the categorizer only for open pairs)"),
           dashboard_to: Path = DASHBOARD_OPT):
    """Ingest a file, a directory or objects in a bucket under a frozen schema. Unknowns go to proposals, never to
    the schema. PDFs, workbooks, Word and PowerPoint files, emails, web pages, subtitles, images and recordings are
    converted to text first, by the converter their source's format names (decision 111)."""
    from . import blobs
    from .media import MissingConverter, route_files
    eng = engine(live, replay_only, decision=not no_decision)
    if blobs.is_url(path):          # decision 112: read every object first, so the agent pre-pass sees the same bytes
        try:
            conn = blobs.resolve(path, connection)
            files = blobs.read(conn, blobs.list_objects(conn, path, glob))
        except Exception as e:  # noqa: BLE001 - CLI boundary
            fail(f"{path}: {type(e).__name__}: {str(e).splitlines()[0]}")
        if not files:
            fail(f"no objects match {blobs.target(path, glob)} on connection {conn.name}")
        root = blobs.prefix(path, [f.url for f in files])
    else:
        if connection:
            fail("--connection is for an s3:// PATH")
        p = Path(path)
        files = sorted(f for f in p.glob(glob) if f.is_file()) if p.is_dir() else [p]
        root = p if p.is_dir() else None
    skipped: list[dict] = []
    if kind:
        by_kind = {kind: files}
    else:
        by_kind, skipped = route_files(eng.schema, files, root)
        if not by_kind:
            fail("no file could be given a source kind: pass --kind, or add route: globs to schema.yaml; "
                 + "; ".join(f"{s['file']}: {s['reason']}" for s in skipped[:5]))
    results, agent = [], None
    if not replay_only:   # an `agent` engine with a harness answers the missing prompts first (decision 78)
        from .harness import answer_missing
        for k, fs in by_kind.items():
            try:
                a = answer_missing(eng.cfg, eng.conn, fs, k, discover)
            except MissingConverter as e:
                fail(str(e), EXIT_DEP)
            except Exception as e:  # noqa: BLE001 - CLI boundary
                fail(f"agent harness: {type(e).__name__}: {e}")
            if a:
                agent = a if agent is None else {"prompts": agent["prompts"] + a["prompts"],
                                                 "runs": agent["runs"] + a["runs"]}
        failed = [b for r in (agent or {}).get("runs", []) for b in r["failed"]]
        if failed:
            fail(f"the agent harness failed {len(failed)} batch(es); answered ones are cached, so rerunning "
                 "`owler ingest` asks only for the rest. Calls logged in: "
                 + ", ".join(r["folder"] + "/run-log.jsonl" for r in agent["runs"] if r["failed"]), EXIT_CHECK)
    try:
        for k, fs in by_kind.items():
            for f in fs:
                if isinstance(f, blobs.Blob):
                    r = {"file": f.url, **({} if kind else {"kind": k}), **eng.ingest_blob(f, k, force, discover)}
                else:
                    r = {"file": str(f), **({} if kind else {"kind": k}), **eng.ingest_file(f, k, force, discover)}
                results.append(r)
    except MissingConverter as e:
        fail(str(e), EXIT_DEP)
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line with the type
        fail(f"{type(e).__name__}: {e}")
    warn_limits(results, eng.cfg)
    cons = None
    if consolidate:                                   # decision 106
        from . import consolidate as co
        cons = co.run(eng, apply=True, decide=not no_decision)
        cons = {k: v for k, v in cons.items() if not k.endswith("_list") and k not in ("merges", "refused")} | {
            "refused": len(cons["refused"])}
    _ingest_report(eng, results, report_to)
    post_dashboard(eng, dashboard_to)
    emit({"ingested": results, **({"skipped": skipped} if skipped else {}), "llm_calls": eng.llm.calls,
          "llm_cache_hits": eng.llm.hits,
          **({"agent": agent} if agent else {}), **({"consolidate": cons} if cons else {})})


@app.command("ingest-db")
def ingest_db(connection: str = typer.Argument(..., help="A name from the connections profile, or a .sqlite/.db/"
                                                         ".duckdb file"),
              kind: list[str] = typer.Option(None, "--kind", help="`format: sql` source(s) in schema.yaml "
                                                                   "(default: all of them)"),
              force: bool = False, discover: bool = typer.Option(False, help="Discovery mode for S1 on the rows"),
              report_to: Path = typer.Option(None, "--report", help="Write an ingestion report (markdown)"),
              dashboard_to: Path = DASHBOARD_OPT):
    """Read `format: sql` sources from a database, read-only, and ingest the rows (decisions 80, 81)."""
    eng = engine()
    kinds = kind or [k for k, s in eng.schema.sources.items() if s.format == "sql"]
    if not kinds:
        fail("schema.yaml has no `format: sql` source")
    results = []
    try:
        conn = connections.resolve(connection)
        for k in kinds:
            results.append({"file": f"db:{conn.name}/{k}", **eng.ingest_db(conn, k, force, discover)})
    except Exception as e:  # noqa: BLE001 - CLI boundary
        fail(f"ingest-db: {type(e).__name__}: {e}")
    _ingest_report(eng, results, report_to)
    post_dashboard(eng, dashboard_to)
    emit({"ingested": results, "connection": conn.describe()})


@app.command("ingest-git")
def ingest_git(repo: Path, kind: str = typer.Option(None, help="Source kind (default git_log; with --files, the "
                                                                "`format: code` kind to use)"),
               files: list[str] = typer.Option(None, "--files", help="Ingest the repository's files matching this "
                                               "glob at --commit instead of its log (repeatable, e.g. 'src/**/*.py')"),
               commit: str = typer.Option("HEAD", help="With --files: the commit, tag or branch to read the files at"),
               live: bool = False, replay_only: bool = False,
               no_decision: bool = False, force: bool = False, discover: bool = False,
               report_to: Path = typer.Option(None, "--report", help="Write an ingestion report (markdown) for this log"),
               dashboard_to: Path = DASHBOARD_OPT):
    """Ingest a git repository's commit log, or with --files its files at a pinned commit (decision 89): each fact
    then cites `path:lines @ commit`."""
    eng = engine(live, replay_only, decision=not no_decision)
    try:
        if files:
            if not kind:
                fail("--files needs --kind: a source with `format: code` in schema.yaml")
            results = eng.ingest_code(repo, kind, files, commit, force, discover)
        else:
            results = [eng.ingest_git(repo, kind or "git_log", force)]
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line with the type
        fail(f"{type(e).__name__}: {e}")
    warn_limits(results, eng.cfg)
    _ingest_report(eng, results, report_to)
    post_dashboard(eng, dashboard_to)
    emit(results[0] if not files else {"ingested": results})


@app.command()
def search(text: str, cls: str = typer.Option(None, "--class"), k: int = 5):
    emit(query.search(reader(), text, cls, k))


@app.command()
def entity(ref: str, cls: str = typer.Option(None, "--class"), as_of: str = typer.Option(None, help="ISO time"),
           predicate: list[str] = typer.Option(None, "--predicate", help="Only these verbs (repeatable)"),
           other: list[str] = typer.Option(None, "--other-class", help="Only facts whose other end has this class "
                                           "(repeatable, subclasses included)"),
           depth: int = typer.Option(1, help="2-6: also the neighbourhood within that many facts")):
    """One entity with its cited facts, optionally filtered and with its neighbourhood (decision 85)."""
    r = query.entity_view(reader(), ref, cls, as_of, predicate or None, other or None, depth)
    emit(r, EXIT_ERR if "error" in r else EXIT_OK)


@app.command("path")
def path_cmd(source: str, target: str, max_depth: int = typer.Option(4, help="1-6"),
             predicate: list[str] = typer.Option(None, "--predicate", help="Only walk these verbs (repeatable)"),
             as_of: str = typer.Option(None, help="ISO time")):
    """Shortest chain of facts between two entities, each step with its quote (decision 85). Exit 2 when none."""
    from . import graph
    r = graph.path(reader(), source, target, max_depth, predicate or None, as_of=as_of)
    emit(r, EXIT_ERR if "error" in r else EXIT_OK if r["found"] else EXIT_CHECK)


@app.command()
def evidence(assertion_id: str):
    r = query.evidence(reader(), assertion_id)
    emit(r, EXIT_ERR if "error" in r else EXIT_OK)


@app.command()
def sparql(query_text: str, as_of: str = typer.Option(None), limit: int = 200):
    eng = reader()
    try:
        result = query.sparql(eng, query_text, as_of, limit)
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line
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


def schema_summary(sc) -> dict:
    """Classes and verbs of a schema with what each verb means and why it is there (decision 83)."""
    from .schema import alias_texts
    preds = {}
    for n, d in sc.predicates.items():
        card = {"objects": "one" if d.one_object() else "many", "subjects": "one" if d.one_subject() else "many"}
        preds[n] = {"domain": d.domains(), "range": d.ranges(), "reads_as": d.verb, "inverse": d.inverse,
                    "cardinality": card, "same_as": d.same_as_list(), "s1": d.s1, "description": d.description,
                    "reason": d.reason, "aliases": alias_texts(d.aliases)}
    return {"id": sc.id, "name": sc.name, "version": sc.version, "extends": sc.extends,
            "classes": {n: {"parent": d.parent, "description": d.description, "aliases": alias_texts(d.aliases)}
                        for n, d in sc.classes.items()},
            "predicates": preds}


@app.command()
def drift(root: Path = typer.Option(None, "--root", help="Folder to look for `file:NAME` sources that have no "
                                    "recorded origin (stores ingested before decision 88)"),
          limit: int = typer.Option(20, help="Facts and new items listed per source")):
    """Compare the store with each source's current state (decision 88): facts whose quote is gone from the file,
    table or repository they came from, and new sections, rows or commits not ingested yet. Exit 2 on any drift.
    Read-only; re-ingest a source to catch up."""
    from . import drift as dr
    r = dr.check(reader(), root, limit)
    emit(r, EXIT_CHECK if r["drifted"] else EXIT_OK)


@app.command()
def consolidate(apply: bool = typer.Option(False, "--apply", help="Merge and decide (default: only list the plan)"),
                decide: bool = typer.Option(True, "--decide/--no-decide", help="Ask the categorizer about merge "
                                            "proposals the name rules leave open (with --apply)"),
                agent: bool = typer.Option(True, "--agent/--no-agent", help="For classes with `merge: {agent: "
                                           "true}`, ask the profile's agent engine which names are one thing "
                                           "(with --apply; decision 109)"),
                dashboard_to: Path = DASHBOARD_OPT):
    """One name, one thing (decisions 103, 106, 109). Deterministic first: names that are one spelling merge (same
    class); the same name under two classes merges into the best supported one, or into a subclass that refines a
    parser's generic class; pending merge proposals are accepted or rejected by name rules. The categorizer only
    answers the pairs the rules leave open, and only when sure; the rest stay pending. Every decision is an audited
    proposal decided by `consolidate`. Classes marked `merge: {agent: true}` then go to the agent engine (people
    under a full name and a handle); its sure groups merge, likely ones stay pending."""
    from . import consolidate as co
    eng = engine(decision=apply and decide)
    r = co.run(eng, apply, decide, agent=agent)
    if r.get("merged") or r.get("decided", {}).get("accepted"):
        post_dashboard(eng, dashboard_to)
    emit(r)


@app.command()
def locate(ref: str = typer.Argument(None, help="Entity (id, key or name); all entities when omitted"),
           cls: str = typer.Option(None, "--class"),
           check: bool = typer.Option(True, "--check/--no-check", help="Check tables against the connections "
                                      "profile and repo paths against git"),
           repo: list[str] = typer.Option(None, "--repo", help="NAME=FOLDER for repo: locations (repeatable)")):
    """Where an entity lives (decision 92): its locatedIn* facts (tables, repos, pipelines, object stores, semantic
    models), each checked where possible. Exit 2 when a check fails."""
    from . import locations
    repos = dict(r.split("=", 1) for r in repo or [] if "=" in r)
    r = locations.locate(reader(), ref, cls, check, repos)
    emit(r, EXIT_ERR if "error" in r else EXIT_CHECK if r["failed"] else EXIT_OK)


def _questions_file(path: Path | None) -> Path:
    p = path or (load_cfg().domain / "questions.yaml")
    if not p.is_file():
        fail(f"no question battery at {p} (questions.yaml in the domain, or --file)")
    return p


@questions_app.command("score")
def questions_score(answers: Path, file: Path = typer.Option(None, "--file", help="Default: the domain's "
                                                             "questions.yaml"),
                    citations: bool = typer.Option(True, "--citations/--no-citations",
                                                   help="Verify quoted passages against the store's sources")):
    """Score an answers file (JSON {id: answer} or {id: {answer, tokens, seconds}}): correctness, recall of
    expected names, verified citations, tokens (decision 94). Exit 2 when an answer is wrong."""
    from . import questions
    qs = questions.load(_questions_file(file))
    r = questions.score(qs, json.loads(answers.read_text()), reader() if citations else None)
    emit(r, EXIT_OK if r["correct"] == r["questions"] else EXIT_CHECK)


@questions_app.command("run")
def questions_run(cmd: str = typer.Option(..., "--cmd", help="Agent command; {prompt} is one argument, e.g. "
                                          "'claude -p --output-format json --mcp-config owler-mcp.json {prompt}'"),
                  out: Path = typer.Option(..., "--out", help="Answers file (resumed if it exists)"),
                  with_owler: bool = typer.Option(True, "--with-owler/--without-owler",
                                                  help="Prompt for the Owler MCP tools, or for reading the files"),
                  data: Path = typer.Option(None, help="--without-owler: the folder the agent reads (default: the "
                                            "domain's data/)"),
                  file: Path = typer.Option(None, "--file")):
    """Ask every question of the battery to an agent, one call each, and save the answers for `questions score`.
    Each call is a live agent run: it costs tokens (decision 94)."""
    from . import questions
    qf = _questions_file(file)
    questions.run(questions.load(qf), cmd, with_owler, data or (qf.parent / "data"), out)
    emit({"written": str(out)})


@map_app.command("draft")
def map_draft(model: Path = typer.Option(None, "--from", help="An Apache Ossie model (YAML, spec 0.3)"),
              db: str = typer.Option(None, "--from-db", help="A connection name or database file: read its "
                                     "catalog (tables, primary and foreign keys) instead; SQLite and DuckDB"),
              table: list[str] = typer.Option(None, "--table", help="With --from-db: only these tables (repeatable)"),
              out: Path = typer.Option(None, "--out", help="Write the draft here (default: print it)")):
    """Draft classes, predicates and `format: sql` sources with `map:` from an Ossie semantic model or a database's
    catalog: datasets/tables -> classes and keys, relationships/foreign keys -> links, fields/columns -> literals.
    Writes a draft for review; schema.yaml is never edited (decision 93)."""
    import yaml as _yaml

    from . import connections, ossie
    if bool(model) == bool(db):
        fail("give one of --from MODEL or --from-db CONNECTION")
    try:
        if db:
            doc, origin = ossie.from_catalog(connections.resolve(db), table or None), f"catalog of {db}"
        else:
            doc, origin = _yaml.safe_load(model.read_text()), model.name
        text, notes = ossie.draft_yaml(doc, origin)
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line with the type
        fail(f"{type(e).__name__}: {e}")
    if out:
        out.write_text(text)
        emit({"written": str(out), "notes": notes})
    if State.json:
        emit({"draft": text, "notes": notes})
    close_all()
    print(text)


@app.command("pack")
def pack_cmd(out: Path = typer.Option(Path("owler-pack"), "--out", help="Folder for pack.md and pack.jsonld"),
             max_tokens: int = typer.Option(30000, "--max-tokens", help="Budget for pack.md (characters / 4)"),
             visibility: str = typer.Option(None, help="Only what this audience may see (decision 86)"),
             profile: str = typer.Option(None, help="Audience profile (decision 86)")):
    """A compact context pack for agents (decision 87): the most central entities with their key facts and one
    quote each, under a token budget, as markdown and JSON-LD. Read-only."""
    from . import pack
    st = reader()
    if visibility or profile:
        from . import audience
        try:
            st = audience.view(st, visibility or "internal", profile)
        except ValueError as e:
            fail(str(e))
    r = pack.build(st, max_tokens)
    out.mkdir(parents=True, exist_ok=True)
    (out / "pack.md").write_text(r.pop("markdown"))
    (out / "pack.jsonld").write_text(json.dumps(r.pop("jsonld"), indent=1, ensure_ascii=False))
    emit({**r, "written": [str(out / "pack.md"), str(out / "pack.jsonld")]})


@app.command("schema")
def schema_cmd(json_schema: bool = typer.Option(False, "--json-schema",
                                                help="Print the JSON Schema of schema.yaml (decision 105) and exit")):
    """The domain's classes and verbs: domain -> range, how each reads, its inverse, how many values each end may
    have, and why it is in the schema (decision 83). Reads schema.yaml only; no store needed."""
    from .schema import json_schema as js
    from .schema import load_schema
    if json_schema:
        print(json.dumps(js(), indent=2, ensure_ascii=False))
        raise typer.Exit(EXIT_OK)
    try:
        sc = load_schema(load_cfg().domain / "schema.yaml")
    except ValueError as e:
        fail(str(e))
    r = schema_summary(sc)
    if State.json:
        emit(r)
    print(f"schema {r['id'] + ' ' if r['id'] else ''}{r['version']}" + (f": {r['name']}" if r["name"] else "")
          + (f" (extends {', '.join(r['extends'])})" if r["extends"] else ""))
    print("\nclasses:")
    for n, c in r["classes"].items():
        print(f"  {n}" + (f" < {c['parent']}" if c["parent"] else "") + (f": {c['description']}" if c["description"] else ""))
    print("\nverbs:")
    for n, p in r["predicates"].items():
        card = p["cardinality"]
        print(f"  {n}: {' | '.join(p['domain'])} -> {' | '.join(p['range'])}"
              f"  [{card['subjects']}-to-{card['objects']}]" + (f"  inverse {p['inverse']}" if p["inverse"] else ""))
        if p["reads_as"]:
            print(f"      reads as: {p['reads_as']}")
        if p["reason"]:
            print(f"      why: {p['reason']}")
    raise typer.Exit(EXIT_OK)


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
    manifest = snapshot_manifest(eng, counts)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    emit({"written": str(out), "rows": counts, "manifest": manifest})


MANIFEST = "manifest.json"


def snapshot_manifest(st: Store, counts: dict) -> dict:
    """What a Parquet snapshot holds and which Owler wrote it; `import-parquet` checks `store_format`."""
    from . import __version__
    meta = {r["key"]: r["value"] for r in st.conn.execute("SELECT key, value FROM meta")}
    return {"owler_version": __version__, "store_format": int(meta.get("store_format", 0)),
            "schema_version": st.schema.version, "embed_dim": int(meta.get("embed_dim", 0)),
            "embed_id": meta.get("embed_id"), "rows": counts}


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
    mf = directory / MANIFEST           # snapshots from before the manifest: the format is in meta.parquet, or 0
    snap_format = int(json.loads(mf.read_text())["store_format"] if mf.exists() else meta.get("store_format", 0))
    if snap_format > STORE_FORMAT:
        fail(f"snapshot store format {snap_format} is newer than this owler understands ({STORE_FORMAT}): upgrade owler",
             EXIT_DEP)
    counts = {}
    eng.conn.execute("BEGIN TRANSACTION")
    try:
        for t in TABLES:
            if t == "meta":
                continue
            f = (directory / f"{t}.parquet").as_posix()
            eng.conn.execute(f"INSERT INTO {t} BY NAME SELECT * FROM read_parquet(?)", (f,))
            counts[t] = eng.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        migrate(eng.conn, snap_format)              # an older snapshot gets the same upgrades as an older store
        eng.conn.execute("COMMIT")
    except Exception as e:  # noqa: BLE001 - reported with its type; nothing was imported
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
    eng.backfill_doc_entities()                    # sources from a snapshot older than source.doc_entity
    emit({"imported": counts, "store_format": {"snapshot": snap_format, "store": STORE_FORMAT}})


@app.command("migrate")
def migrate_cmd():
    """Upgrade the store to this owler's format (writers do it on open; readers refuse an older store)."""
    eng = engine(decision=False)
    before, after = eng.migrated
    emit({"store_format": {"before": before, "after": after}, "migrated": before != after})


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
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line
        fail(f"sql: {e}")
    emit({"rows": [dict(r) for r in rows], "count": len(rows)})


@app.command("eval")
def eval_cmd(gold: Path = typer.Option(None, help="gold.yaml; default <domain>/gold.yaml")):
    eng = reader()
    r = run_eval(eng, gold or eng.cfg.domain / "gold.yaml")
    emit(r, EXIT_OK if r["passed"] else EXIT_CHECK)


@app.command()
def mcp(allow_review: bool = typer.Option(False, help="Also expose accept/reject tools (opens the store read-write)"),
        dashboard_to: Path = DASHBOARD_OPT,
        visibility: str = typer.Option(None, help="Serve only what this audience may see: public | customer | "
                                       "internal (schema.yaml `visibility`, decision 86)"),
        profile: str = typer.Option(None, help="Audience profile: also hide elements whose `profiles` omit it")):
    """Serve the MCP tools over stdio (for Claude Code or any MCP client). Read-only unless --allow-review.
    Without --home, -w or OWLER_HOME it serves the whole workspace: `owler_ontologies` lists the ontologies and every
    tool takes an `ontology` argument (decision 108)."""
    from .mcp_server import build_server
    if State.home_from == "default":
        if allow_review or visibility or profile:
            fail("--allow-review, --visibility and --profile need one store: add -w NAME or --home DIR")
        build_server(None, workspace=paths.workspace_root()).run()
        return
    if visibility or profile:
        if allow_review:
            fail("--visibility/--profile serve a read-only view; drop --allow-review")
        from . import audience
        try:
            st = audience.view(reader(), visibility or "internal", profile)
        except ValueError as e:
            fail(str(e))
        for w in st.audience["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        build_server(st).run()
        return
    if allow_review:
        st = engine(decision=False)
        if dashboard_to is not None:
            st.after_write = dashboard_hook(dashboard_to)      # each accepted MCP review decision refreshes it
    else:
        st = reader()
    build_server(st, allow_review=allow_review).run()


@workspace_app.command("list")
def workspace_list(text: str = typer.Argument(None, help="Keep ontologies whose name, schema or classes mention it"),
                   counts: bool = typer.Option(True, help="Open each store read-only for its counts")):
    """The ontologies in the workspace, with their schema and size; `locked` while a writer has the store."""
    from . import workspace as ws
    out = ws.listing(None, text, counts)
    if State.json:
        emit(out)
    print(f"workspace: {out['workspace']}")
    for o in out["ontologies"]:
        size = f"{o['entities']} entities, {o['assertions']} facts" if o.get("state") == "ready" else o.get("state", "")
        print(f"  {o['name']:<20} {o.get('title', ''):<28} {size}"
              + (f"  ({o['error']})" if o.get("error") else ""))
    close_all()


@workspace_app.command("import")
def workspace_import(src: Path = typer.Argument(..., help="An existing store folder (holds config.json)"),
                     name: str = typer.Option(..., "--as", help="Ontology name in the workspace"),
                     domain: Path = typer.Option(None, "--domain", help="Domain to copy (default: the one the store saved)"),
                     copy_domain: bool = typer.Option(True, help="Copy the domain into NAME/domain (the bundled "
                                                      "reference domain is never copied)"),
                     move: bool = typer.Option(False, help="Move the store instead of copying it")):
    """Bring a store from anywhere (for example an old `./.owler/...`) into the workspace as NAME."""
    from . import workspace as ws
    try:
        emit(ws.import_store(src, name, domain=domain, copy_domain=copy_domain, move=move))
    except ws.WorkspaceError as e:
        fail(str(e))


@app.command()
def doctor():
    """Check the local stack: schema, DuckDB, model server, embeddings, categorizer."""
    import os

    from .doctor import run_checks
    saved = (State.home / "config.json").exists()
    dom = State.domain or (None if saved else (Path(os.environ["OWLER_DOMAIN"]) if os.environ.get("OWLER_DOMAIN")
                                               else paths.reference_domain()))
    checks = run_checks(Config.load(State.home, dom), ENV_FILES)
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
    # an explicit --home keeps the old layout (HOME/demo); otherwise the demo is an ontology of the workspace
    home = {"home": State.home / "demo", "workspace": State.home}.get(State.home_from, paths.workspace_root() / "demo")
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
        runs = [{"file": r["file"], "accepted": r.get("accepted", 0), "quarantined": r.get("quarantined", 0),
                 "seconds": r.get("seconds"), **{k: v for k, v in r.items() if "truncated" in k or "windows" in k}}
                for r in reference.ingest(eng, domain)]          # files, then the team database's tables
        warn_limits(runs, cfg)
        res = run_eval(eng, domain / "gold.yaml")
        adr7 = query.entity_view(eng, "ADR-7", "Decision")
        out = {"home": str(home), "runs": runs, "stats": query.stats(eng), "eval": res,
               "adr7": [(o["predicate"], (o["object"].get("key") or o["object"].get("label")) if isinstance(o["object"], dict) else o["object"],
                         (o["evidence"][0]["quote"][:60] if o["evidence"] else None)) for o in adr7.get("outgoing", [])]}
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line with the type
        fail(f"demo: {type(e).__name__}: {e}", EXIT_DEP)
    post_dashboard(eng, dashboard_to)
    if State.json:
        emit(out, EXIT_OK if res["passed"] else EXIT_CHECK)
    print(f"Built store at {home}/owler.db from {domain}/data (files and the team database)\n")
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
    print(f"\nTry next:  uv run owler --home {home} entity ADR-7   |   ... entity team/data   |   ... search 'which storage did we choose'   |   ... sql 'select * from assertion limit 5'")
    raise typer.Exit(EXIT_OK if res["passed"] else EXIT_CHECK)


@cache_app.command("export")
def cache_export(file: Path):
    eng = reader()
    rows = eng.conn.execute("SELECT key, response FROM llm_cache ORDER BY key").fetchall()
    file.write_text("".join(json.dumps({"key": r["key"], "response": r["response"]}) + "\n" for r in rows))
    emit({"written": str(file), "entries": len(rows)})


def _profile_summary(p: Path) -> str:
    """The first comment line of a shipped profile: what it is for."""
    for line in p.read_text().splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
    return ""


def _store_profile() -> Path | None:
    """The store whose profile `--store` installs to: the one -w / --home / OWLER_HOME named (decision 110)."""
    if not (State.home / "config.json").is_file():
        fail(f"{State.home} is not an Owler store (no config.json): name one with -w NAME or --home DIR")
    return State.home / "models.yaml"


@profile_app.command("list")
def profile_list():
    """The models profiles shipped with Owler, where `install` would put one, and the profile this store uses."""
    from .roles import find_models_file
    d = paths.profiles_dir()
    try:
        active = find_models_file(State.home)
    except FileNotFoundError as e:
        active = f"error: {e}"
    emit({"profiles": {p.stem: _profile_summary(p) for p in sorted(d.glob("*.yaml"))},
          "install_to": str(paths.config_dir() / "models.yaml"),
          "install_to_store": str(State.home / "models.yaml"),
          "active": str(active) if active else None})


@profile_app.command("install")
def profile_install(name: str = typer.Argument(..., help="A name from `owler profile list` (e.g. claude-agent) "
                                                       "or the path of a models.yaml"),
                    store: bool = typer.Option(False, "--store", help="Install into the store -w/--home names, for "
                                               "that ontology only, instead of ~/.config/owler"),
                    force: bool = typer.Option(False, help="Replace an existing models.yaml")):
    """Copy a profile to ~/.config/owler/models.yaml (OWLER_CONFIG_DIR overrides the folder), or with --store to the
    ontology's own models.yaml, which beats the user's (OWLER_MODELS still beats both)."""
    from .roles import load_models
    src = paths.profiles_dir() / f"{name.removesuffix('.yaml')}.yaml"
    if not src.is_file() and Path(name).is_file():
        src = Path(name)
    if not src.is_file():
        fail(f"no profile {name!r}: one of {sorted(p.stem for p in paths.profiles_dir().glob('*.yaml'))} "
             "or the path of a models.yaml")
    try:
        load_models(src)
    except ValueError as e:
        fail(f"not a valid models profile: {e}")
    dst = _store_profile() if store else paths.config_dir() / "models.yaml"
    if dst.exists() and not force:
        fail(f"{dst} exists: pass --force to replace it")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(src.read_text())
    out = {"installed": name, "to": str(dst), "next": "owler doctor"}
    if os.environ.get("OWLER_MODELS"):
        out["warning"] = f"OWLER_MODELS={os.environ['OWLER_MODELS']} is set and beats this file"
    emit(out)


@profile_app.command("remove")
def profile_remove():
    """Delete the store's own models.yaml (-w/--home): the ontology goes back to the user's profile."""
    f = _store_profile()
    if not f.exists():
        fail(f"{f} does not exist: this store already uses the user's profile")
    f.unlink()
    from .roles import find_models_file
    emit({"removed": str(f), "now": str(find_models_file(State.home) or "none (offline mode)")})


@categorizer_app.command("status")
def categorizer_status():
    """What the models profile binds as categorizer and whether it answers."""
    from .categorizer_setup import status
    emit(status())


@categorizer_app.command("setup")
def categorizer_setup(backend: str = typer.Option("auto", help="auto (by OS and hardware), mlx (Apple Silicon) or "
                                                               "torch (Linux, Windows, Intel macOS: CUDA, ROCm or CPU)"),
                      url: str = typer.Option(None, help="Bind an existing System One server instead of starting one "
                                                         "(e.g. http://gpu-box:8000/v1)"),
                      device: str = typer.Option("auto", help="torch backend: auto, cuda, mps or cpu"),
                      torch_index: str = typer.Option(None, help="torch backend: a PyTorch wheel index for uv (a CUDA "
                                                                 "build on Windows, a ROCm build on Linux)"),
                      api_key_env: str = typer.Option(None, help="With --url: the environment variable holding the "
                                                                 "server's key"),
                      model_dir: Path = typer.Option(None, help="Model folder (default: Owler's data folder, an oMLX "
                                                                "copy for mlx, else download)"),
                      port: int = typer.Option(8000, help="Loopback port for the server"),
                      trust_remote_code: bool = typer.Option(False, help="Allow the Python shipped in the model "
                                                                         "folder to execute"),
                      download: bool = typer.Option(True, help="Download the model when no folder is found"),
                      write_profile: bool = typer.Option(True, help="Bind the server as categorizer in models.yaml"),
                      idle_timeout: int = typer.Option(1800, help="mlx backend: seconds without a request before the "
                                                                  "server exits (0 = never)"),
                      max_memory_gb: float = typer.Option(8.0, help="mlx backend: memory budget; the server exits "
                                                                    "when it stays over it after a request")):
    """Prepare a categorizer for this machine when none is set (any OS), or bind one that runs elsewhere.
    Optional: Owler runs without one. `owler categorizer status` shows what this machine would use."""
    from .categorizer_setup import setup
    try:
        out = setup(model_dir=model_dir, port=port, trust_remote_code=trust_remote_code, download_ok=download,
                    write_profile=write_profile, backend=backend, device=device, url=url, torch_index=torch_index,
                    api_key_env=api_key_env, idle_timeout=idle_timeout, max_memory_gb=max_memory_gb)
    except PermissionError as e:
        fail(str(e), EXIT_DEP)
    except Exception as e:  # noqa: BLE001 - CLI boundary
        fail(f"categorizer setup: {type(e).__name__}: {e}", EXIT_DEP)
    emit(out)


@categorizer_app.command("stop")
def categorizer_stop():
    """Stop the runner `categorizer setup` started."""
    from .categorizer_setup import stop
    emit(stop())


@connections_app.command("list")
def connections_list(check: bool = typer.Option(False, help="Probe each connection with SELECT 1")):
    """The connections profile in effect and its connections (DSNs are never printed)."""
    try:
        f = connections.find_file()
        prof = connections.load(f)
    except Exception as e:  # noqa: BLE001 - CLI boundary
        fail(str(e))
    out = {"file": str(f) if f else None, "searched": [str(p) for p in connections.candidates()],
           "connections": {}}
    for name, c in (prof.connections.items() if prof else []):
        out["connections"][name] = {"source": c.describe(), **({"error": connections.probe(c)} if check else {})}
    emit(out)


@connections_app.command("init")
def connections_init(force: bool = typer.Option(False, help="Replace an existing connections.yaml")):
    """Copy the connections template to ~/.config/owler/connections.yaml (OWLER_CONFIG_DIR overrides the folder)."""
    dst = paths.config_dir() / "connections.yaml"
    if dst.exists() and not force:
        fail(f"{dst} exists: pass --force to replace it")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text((paths.profiles_dir() / "connections" / "example.yaml").read_text())
    emit({"written": str(dst), "next": "edit it, then `owler connections list --check`"})


@agent_app.command("prompts")
def agent_prompts(paths: list[Path], kind: str = typer.Option(..., "--kind", help="Source kind from schema.yaml"),
                  glob: str = typer.Option("*", help="Pattern when PATH is a directory"),
                  discover: bool = typer.Option(False, help="Prompts for `ingest --discover` (the s1_discoverer role)"),
                  out: Path = typer.Option(..., "--out", help="Empty folder for batch-NNN.json files and TASK.md"),
                  batch: int = typer.Option(15, help="Prompts per batch (one agent answers one batch)")):
    """Write the S1 prompts an ingest of PATHS still needs, in batches for a coding agent. Only reads the store.
    Several paths (files or folders, each folder read with --glob) share one batch folder."""
    from .agent import collect_prompts, write_batches
    cfg = load_cfg()
    files = [f for path in paths
             for f in (sorted(p for p in path.glob(glob) if p.is_file()) if path.is_dir() else [path])]
    try:
        res = write_batches(collect_prompts(cfg, files, kind, discover), out, batch)
    except Exception as e:  # noqa: BLE001 - CLI boundary
        fail(f"{type(e).__name__}: {e}")
    emit(res)


@agent_app.command("answers")
def agent_answers(folder: Path):
    """Validate the agent's answers-NNN.json against their batches and load them into the S1 cache."""
    from .agent import import_answers
    eng = engine(decision=False)
    st = import_answers(eng.conn, folder)
    emit(st, EXIT_OK if not (st["missing"] or st["invalid"]) else EXIT_CHECK)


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
        if record:                                  # an agent engine with a harness answers first (decision 78)
            from .harness import answer_missing
            by_kind: dict[str, list[Path]] = {}
            for kind, f in reference.file_steps(domain):
                by_kind.setdefault(kind, []).append(f)
            for kind, files in by_kind.items():
                a = answer_missing(eng.cfg, eng.conn, files, kind)
                if a and any(r["failed"] for r in a["runs"]):
                    fail(f"agent harness failed batches for {kind}: rerun `owler smoke --record`", EXIT_CHECK)
        reference.ingest(eng, domain)
        if record:
            rows = eng.conn.execute("SELECT key, response FROM llm_cache ORDER BY key").fetchall()
            cache_file.write_text("".join(json.dumps({"key": r["key"], "response": r["response"]}) + "\n" for r in rows))
            write_recorded_profile(cfg, domain)
        res = run_eval(eng, domain / "gold.yaml")
        res["stats"] = query.stats(eng)
        emit(res, EXIT_OK if res["passed"] else EXIT_CHECK)
    except typer.Exit:
        raise
    except Exception as e:  # noqa: BLE001 - CLI boundary: one clean error line with the type
        fail(f"smoke: {type(e).__name__}: {e}")
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    app()
