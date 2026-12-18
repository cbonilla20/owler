"""`owler doctor`: named checks of the local stack. Each check returns a detail string or raises with the problem."""

from __future__ import annotations

from pathlib import Path

import httpx

from . import paths, thresholds
from .config import Config
from .roles import auth_headers, find_models_file, is_loopback
from .schema import load_schema


def run_checks(cfg: Config, env_files: list[str]) -> list[dict]:
    """Every check as {check, ok, detail, required}. Required checks failing means exit 3 (dependency missing)."""
    checks = []

    def chk(name, fn, required=True):
        try:
            checks.append({"check": name, "ok": True, "detail": fn(), "required": required})
        except Exception as e:  # noqa: BLE001 - every failure is reported as a failed check, never a crash
            checks.append({"check": name, "ok": False, "detail": f"{type(e).__name__}: {e}", "required": required})

    from . import __version__
    from .db import STORE_FORMAT
    chk("version", lambda: f"owler {__version__}, store format {STORE_FORMAT}", required=False)
    chk("config_files", lambda: (f"home={cfg.home.resolve()} domain={cfg.domain.resolve()}; user config dir "
                                 f"{paths.config_dir()}; .env read: {env_files or 'none'}; "
                                 f"models profile: {cfg.models_file or find_models_file(cfg.home) or 'none (offline mode)'}"), required=False)
    chk("domain_schema", lambda: f"{len(load_schema(cfg.domain / 'schema.yaml').classes)} classes in {cfg.domain}/schema.yaml")
    chk("duckdb", lambda: __import__("duckdb").__version__)

    def roles():
        src = (Path(cfg.models_file) if cfg.models_file else None) or find_models_file(cfg.home)
        if src is None:
            return ("no models profile: offline mode (hash embeddings, no categorizer, S1 from recorded answers only). "
                    "Run `owler profile install NAME` (see `owler profile list`; `--store` for this ontology only) or set OWLER_MODELS")
        urls = {u for u in (cfg.llm_base_url, cfg.discover_base_url, cfg.embed_base_url, cfg.decision_url) if u}
        remote = sorted(u for u in urls if not is_loopback(u))
        if remote:
            raise RuntimeError(f"non-local model endpoints (traffic leaves this machine): {remote}")
        cat = "none" if not cfg.categorizer_configured else f"{cfg.decision_name} ({cfg.decision_kind})"
        tk = f", {cfg.llm_template_kwargs}" if cfg.llm_template_kwargs else ""
        return (f"{src}: s1_extractor={cfg.llm_model or 'none'} ({cfg.llm_json}{tk}), "
                f"s1_discoverer={cfg.discover_model or 'same as s1_extractor'}, "
                f"embedder={cfg.embed_model if cfg.embed_provider == 'openai' else 'hash'}, "
                f"categorizer={cat}; all endpoints are loopback")

    chk("model_roles", roles, required=False)
    chk("thresholds", lambda: thresholds.describe(thresholds.table(cfg, load_schema(cfg.domain / "schema.yaml"))),
        required=False)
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
    elif cfg.llm_kind == "agent":
        def agent():
            h = cfg.llm_harness
            if h:
                import shutil
                exe = "claude" if h["name"] == "claude-code" else None
                if exe and not shutil.which(exe):
                    raise RuntimeError(f"harness {h['name']} needs `{exe}` on PATH (install Claude Code and log in)")
                return (f"{cfg.llm_model} is a coding agent: `owler ingest` calls harness {h['name']} per batch of "
                        f"{h['batch']} (decision 78); your documents go to its provider")
            return (f"{cfg.llm_model} is a coding agent (decision 74): no server to call; answers come from "
                    "`owler agent prompts` -> agent -> `owler agent answers`")
        chk("llm_chat", agent, required=False)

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
        chk("categorizer", lambda: "not configured (optional: support and triage checks are skipped; "
                                   "`owler categorizer setup` prepares a local one)", required=False)

    def dbs():
        from . import connections
        f = connections.find_file()
        prof = connections.load(f)
        if not prof:
            return "no connections profile (optional: `owler connections init` for `format: sql` sources)"
        bad = {n: e for n, c in prof.connections.items() if (e := connections.probe(c))}
        if bad:
            raise RuntimeError(f"{f}: " + "; ".join(f"{n}: {e}" for n, e in bad.items()))
        return f"{f}: {', '.join(prof.connections) or 'none'} answered"
    chk("connections", dbs, required=False)

    def converters():                       # decision 111: which rendered formats this machine can read
        from . import media
        from .roles import load_models
        m = load_models(Path(cfg.models_file) if cfg.models_file else None, home=cfg.home)
        st = media.available(m.engine("transcriber") if m else None)
        used = {s.format for s in load_schema(cfg.domain / "schema.yaml").sources.values()}
        bad = {f: why for f, why in st.items() if why and f in used}
        if bad:
            raise RuntimeError("; ".join(f"format {f} needs {why}" for f, why in bad.items()))
        ready = sorted(f for f, why in st.items() if not why)
        later = {f: why for f, why in st.items() if why}
        return f"ready: {', '.join(ready)}" + (f"; not here: {', '.join(f'{f} ({w})' for f, w in later.items())}"
                                               if later else "")
    chk("converters", converters, required=False)
    return checks
