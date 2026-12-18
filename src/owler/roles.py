"""Role-decoupled model configuration: tasks bind to ROLES, `models.yaml` binds roles to ENGINES.

The engine kinds are a fixed registry. A config file can never name a Python import path, so it cannot
make the process import arbitrary code.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

KINDS = ("openai_chat", "agent", "openai_embeddings", "hash", "http_systemone", "transformers_classifier",
         "mlx_classifier", "whisper", "none")
Kind = Literal["openai_chat", "agent", "openai_embeddings", "hash", "http_systemone", "transformers_classifier",
               "mlx_classifier", "whisper", "none"]
HTTP_KINDS = ("openai_chat", "openai_embeddings", "http_systemone")       # reached over the network; may need a key
IN_PROCESS_CATEGORIZERS = ("transformers_classifier", "mlx_classifier")  # optional extras: owler[torch] / owler[mlx]
ROLE_KINDS = {
    "s1_extractor": ("openai_chat", "agent"),
    "s1_discoverer": ("openai_chat", "agent"),   # `ingest --discover`; falls back to s1_extractor when unbound
    "embedder": ("openai_embeddings", "hash"),
    "categorizer": ("http_systemone", "transformers_classifier", "mlx_classifier", "none"),
    # audio and video sources (decision 111): in-process Whisper (mlx-whisper or faster-whisper, `owler[asr]`)
    "transcriber": ("whisper",),
}
DEFAULT_KEY_ENV = "OWLER_LLM_KEY"


class CategorizerThresholds(BaseModel):
    """Categorizer cut-offs. They depend on the model (decision 51: 4-bit scores lower), so they live on its engine."""
    model_config = ConfigDict(extra="forbid")
    support_min: float | None = None
    triage_min: float | None = None


class AgentHarness(BaseModel):
    """How Owler calls a coding agent headlessly for an `agent` engine (decision 78). Present: `owler ingest` answers
    the prompts it still needs itself, in parallel batches; absent: the manual path (`owler agent prompts`/`answers`).
    `name` is a registered harness (`claude-code`, `command`, or one an installed package registers under the entry
    point group `owler.harnesses`), never an import path. `command` runs `cmd`, a template with {model}, {effort},
    {system_file}, {schema_file}: the prompt goes on stdin, the answers JSON comes back on stdout."""
    model_config = ConfigDict(extra="forbid")
    name: str = "claude-code"
    model: str | None = None          # model flag for the harness; default: the engine's `model`
    effort: str | None = None
    jobs: int = 8                     # batches answered at once
    batch: int = 15                   # prompts per call
    timeout: float = 900              # seconds per call
    retries: int = 1
    cmd: str | None = None            # `command` only
    bare: bool = False                # `claude-code` only: --bare (needs ANTHROPIC_API_KEY)

    @model_validator(mode="after")
    def _check(self):
        if self.name == "command" and not self.cmd:
            raise ValueError("harness 'command' needs 'cmd'")
        if self.jobs < 1 or self.batch < 1:
            raise ValueError("harness jobs and batch must be >= 1")
        return self


class EngineSpec(BaseModel):
    """One engine. Nothing machine-specific is built in: URLs, model names, paths and key names all come from here.

    `path` accepts `~` and `${VAR}`. `api_key_env` names the environment variable holding this engine's key
    (default OWLER_LLM_KEY); keys are sent only to loopback URLs unless OWLER_ALLOW_REMOTE=1.
    `agent` (decision 74): no server; a coding agent answers the S1 prompts and its answers are cached under `model`,
    the name that tags them (e.g. claude-haiku-5-5). With `harness`, `owler ingest` calls the agent itself (decision
    78); without it, `owler agent prompts` writes the prompts and `owler agent answers` loads the answers.
    `model` on a categorizer is its identity: the cache key and, for `http_systemone`, the name the server must report.
    """
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    base_url: str | None = None
    model: str | None = None
    json_mode: Literal["schema", "free"] = "schema"
    dim: int | None = None
    path: str | None = None
    device: Literal["auto", "cuda", "mps", "cpu"] = "auto"
    trust_remote_code: bool = False   # executes Python shipped inside the model folder; opt in per engine
    api_key_env: str | None = None
    chat_template_kwargs: dict | None = None   # openai_chat: passed to the server's chat template, e.g.
                                              # {enable_thinking: true}. With oMLX, thinking needs json_mode: free
                                              # (schema-constrained decoding suppresses it; decision 54)
    thresholds: CategorizerThresholds | None = None
    harness: AgentHarness | None = None        # agent: call the coding agent headlessly during ingest (decision 78)
    language: str | None = None                # whisper: the spoken language (e.g. en); None = detect per file

    @model_validator(mode="after")
    def _needs(self):
        need = {"openai_chat": ("base_url", "model"), "agent": ("model",), "openai_embeddings": ("base_url", "model", "dim"),
                "hash": ("dim",), "http_systemone": ("base_url", "model"), "transformers_classifier": ("path",),
                "mlx_classifier": ("path",), "whisper": ("model",), "none": ()}[self.kind]
        for f in need:
            if getattr(self, f) is None:
                raise ValueError(f"engine kind {self.kind!r} needs {f!r}")
        if self.path:
            self.path = os.path.expandvars(os.path.expanduser(self.path))
        if self.thresholds is not None and self.kind not in ("http_systemone", *IN_PROCESS_CATEGORIZERS):
            raise ValueError(f"thresholds only apply to categorizer engines, not {self.kind!r}")
        if self.chat_template_kwargs is not None and self.kind != "openai_chat":
            raise ValueError(f"chat_template_kwargs only applies to openai_chat engines, not {self.kind!r}")
        if self.harness is not None and self.kind != "agent":
            raise ValueError(f"harness only applies to agent engines, not {self.kind!r}")
        if self.language is not None and self.kind != "whisper":
            raise ValueError(f"language only applies to whisper engines, not {self.kind!r}")
        if self.api_key_env is not None and self.kind not in HTTP_KINDS:
            raise ValueError(f"api_key_env only applies to network engines, not {self.kind!r}")
        return self

    @property
    def key_env(self) -> str:
        return self.api_key_env or DEFAULT_KEY_ENV

    @property
    def identity(self) -> str | None:
        """Name that tags cached answers: `model`, else the model folder's name."""
        return self.model or (Path(self.path).name if self.path else None)


class ModelsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    engines: dict[str, EngineSpec]
    roles: dict[str, str]

    @model_validator(mode="after")
    def _roles(self):
        for role, eng in self.roles.items():
            if role not in ROLE_KINDS:
                raise ValueError(f"unknown role {role!r}; known roles: {list(ROLE_KINDS)}")
            if eng not in self.engines:
                raise ValueError(f"role {role!r} points to unknown engine {eng!r}; engines: {list(self.engines)}")
            if self.engines[eng].kind not in ROLE_KINDS[role]:
                raise ValueError(f"role {role!r} needs kind in {ROLE_KINDS[role]}, but engine {eng!r} is "
                                 f"{self.engines[eng].kind!r}")
        return self

    def engine(self, role: str) -> EngineSpec | None:
        return self.engines[self.roles[role]] if role in self.roles else None


def find_models_file(home: Path | None = None) -> Path | None:
    """OWLER_MODELS, then the store's own `models.yaml` (decision 110), then the user's, then a source checkout."""
    env = os.environ.get("OWLER_MODELS")
    if env:
        p = Path(env)
        if not p.exists():
            raise FileNotFoundError(f"OWLER_MODELS points to {p}, which does not exist")
        return p
    if home is not None and (Path(home) / "models.yaml").is_file():
        return Path(home) / "models.yaml"
    from .paths import models_candidates
    for p in models_candidates():          # ~/.config/owler, then a source checkout; the current folder is not trusted
        if p.exists():
            return p
    return None


def load_models(path: Path | None = None, home: Path | None = None) -> ModelsFile | None:
    path = path or find_models_file(home)
    if path is None:
        return None
    try:
        return ModelsFile.model_validate(yaml.safe_load(Path(path).read_text()))
    except Exception as e:
        raise ValueError(f"{path}: {e}") from e


def is_loopback(url: str) -> bool:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "") in ("localhost", "127.0.0.1", "::1")


def auth_headers(key: str | None, url: str) -> dict:
    """Bearer header only for loopback endpoints, unless OWLER_ALLOW_REMOTE=1 (never send the key off this machine by accident)."""
    if not key or not (is_loopback(url) or os.environ.get("OWLER_ALLOW_REMOTE") == "1"):
        return {}
    return {"Authorization": f"Bearer {key}"}


# ---- recorded profiles: which models answered a dataset's s1_cache.jsonl (replay pins them, decision 52f) ----

RECORDED_PROFILE = "recorded-with.yaml"


def recorded_profile(domain: Path) -> Path | None:
    """The models profile a dataset's `s1_cache.jsonl` was recorded with (cache keys include model names)."""
    p = Path(domain) / RECORDED_PROFILE
    return p if p.exists() else None


def write_recorded_profile(cfg, domain: Path) -> None:
    """Record which models answered, so replay uses the same names on any machine. No secrets, no server needed."""
    engines, roles = {"hash_embed": {"kind": "hash", "dim": cfg.embed_dim}}, {"embedder": "hash_embed"}
    if cfg.llm_model and cfg.llm_kind == "agent":
        engines["s1"] = {"kind": "agent", "model": cfg.llm_model}
        roles["s1_extractor"] = "s1"
    elif cfg.llm_model:
        engines["s1"] = {"kind": "openai_chat", "base_url": cfg.llm_base_url, "model": cfg.llm_model, "json_mode": cfg.llm_json}
        if cfg.llm_template_kwargs:
            engines["s1"]["chat_template_kwargs"] = cfg.llm_template_kwargs
        roles["s1_extractor"] = "s1"
    if cfg.categorizer_configured:
        c = {"kind": cfg.decision_kind, "model": cfg.decision_name}
        c.update({"base_url": cfg.decision_url} if cfg.decision_kind == "http_systemone" else {"path": cfg.decision_model})
        if cfg.decision_thresholds:
            c["thresholds"] = dict(cfg.decision_thresholds)
        engines["categorizer"], roles["categorizer"] = c, "categorizer"
    head = ("# Models that recorded s1_cache.jsonl (written by `owler smoke --record`). Replay (tests, smoke, demo --offline)\n"
            "# loads this profile so cache keys match on any machine; no server is contacted.\n")
    (Path(domain) / RECORDED_PROFILE).write_text(head + yaml.safe_dump(
        {"version": 1, "engines": engines, "roles": roles}, sort_keys=False))
