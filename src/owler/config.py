"""Runtime configuration. API keys are read from the environment, never written to disk.

Nothing about a machine is built in (decision 52): model servers, model names, paths and key names come from a
models profile (`models.yaml`). Without one, Owler runs offline: hashing embeddings, no categorizer, and S1 only
from recorded answers.
"""

from __future__ import annotations

import json
import os
from dataclasses import MISSING, asdict, dataclass, field, fields
from pathlib import Path

# Used only when the models profile does not say otherwise. Machine-neutral on purpose.
OFFLINE_EMBED_DIM = 256


@dataclass
class Thresholds:
    """Store-level thresholds (`config.json`). Defaults and precedence: `thresholds.py`; read values through it."""
    merge_auto: float = 0.95
    merge_propose: float = 0.80
    s1_min_quote_len: int = 8
    merge_same_min: float = 0.95
    merge_different_max: float = 0.30
    support_min: float | None = None   # None = the categorizer engine's value (models profile), else the default
    triage_min: float | None = None


@dataclass
class Config:
    home: Path = Path(".owler")
    domain: Path = Path("domain")
    namespace: str = "default"
    models_file: str | None = None        # pin a models profile (fixtures do); None = OWLER_MODELS / HOME/models.yaml / user / checkout
    # Derived from the models profile on every load (None = unset). Role s1_extractor:
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_json: str | None = None           # "schema" | "free" (reasoning models)
    llm_key_env: str | None = None
    llm_template_kwargs: dict | None = None   # chat_template_kwargs sent with every S1 request (e.g. enable_thinking)
    llm_kind: str | None = None               # "openai_chat" | "agent" (answers come from a coding agent, decision 74)
    llm_harness: dict | None = None           # agent: headless harness settings (decision 78)
    # Role s1_discoverer (`ingest --discover`); None = same as s1_extractor
    discover_base_url: str | None = None
    discover_model: str | None = None
    discover_json: str | None = None
    discover_key_env: str | None = None
    discover_template_kwargs: dict | None = None
    discover_kind: str | None = None
    discover_harness: dict | None = None
    # Role embedder
    embed_provider: str | None = None     # "openai" (any OpenAI-compatible /embeddings) | "hash"
    embed_base_url: str | None = None
    embed_model: str | None = None
    embed_dim: int | None = None
    embed_key_env: str | None = None
    # Role categorizer
    decision_kind: str | None = None      # http_systemone | transformers_classifier | mlx_classifier | none
    decision_name: str | None = None      # identity: tags cached answers; an http server must report the same name
    decision_url: str | None = None       # http_systemone
    decision_model: str | None = None     # folder of an in-process categorizer
    decision_trust_remote_code: bool | None = None
    decision_device: str | None = None    # auto | cuda | mps | cpu
    decision_key_env: str | None = None
    decision_thresholds: dict | None = None
    thresholds: Thresholds = field(default_factory=Thresholds)
    # Input limits. Text past a limit is never dropped silently: it is windowed or counted and reported per run.
    s1_max_chars: int = 3500              # characters of one chunk sent to the S1 extractor per call
    s1_overflow: str = "window"           # "window" = overlapping windows, nothing lost | "truncate" = head only
    triage_max_chars: int = 2000          # characters of an issue sent to the triage classifier (head only)
    roles: dict = field(default_factory=dict)   # role -> engine name, filled from the profile (informational)
    overrides: dict = field(default_factory=dict)   # explicit `owler init --flag` values; they beat the profile

    _DERIVED = ("llm_base_url", "llm_model", "llm_json", "llm_key_env", "llm_template_kwargs", "llm_kind",
                "llm_harness",
                "discover_base_url", "discover_model", "discover_json", "discover_key_env", "discover_template_kwargs",
                "discover_kind", "discover_harness",
                "embed_provider", "embed_base_url", "embed_model", "embed_dim", "embed_key_env",
                "decision_kind", "decision_name", "decision_url", "decision_model", "decision_trust_remote_code",
                "decision_device", "decision_key_env", "decision_thresholds")

    def __post_init__(self) -> None:
        # a value passed to the constructor that differs from the dataclass default is an explicit override
        for f in fields(self):
            if f.name in self._DERIVED and f.default is not MISSING and getattr(self, f.name) != f.default:
                self.overrides.setdefault(f.name, getattr(self, f.name))
        self.apply_models()

    def override(self, **kw) -> None:
        """Set values that beat the models profile and survive save/load (used by tests, demo and smoke)."""
        self.overrides.update(kw)
        self.apply_models()

    def apply_models(self) -> None:
        """Resolve roles from the models profile into the flat fields the rest of the code reads.

        Precedence: offline fallbacks < profile < env (OWLER_LLM_MODEL, ...) < explicit overrides."""
        from .roles import load_models

        for k in self._DERIVED:
            setattr(self, k, None)
        m = load_models(Path(self.models_file) if self.models_file else None, home=self.home)
        if m is not None:
            self.roles = dict(m.roles)
            e = m.engine("s1_extractor")
            if e:
                self.llm_base_url, self.llm_model, self.llm_json, self.llm_key_env = e.base_url, e.model, e.json_mode, e.key_env
                self.llm_template_kwargs, self.llm_kind = e.chat_template_kwargs, e.kind
                self.llm_harness = e.harness.model_dump() if e.harness else None
            e = m.engine("s1_discoverer")
            if e:
                self.discover_base_url, self.discover_model, self.discover_json = e.base_url, e.model, e.json_mode
                self.discover_key_env = e.key_env
                self.discover_template_kwargs, self.discover_kind = e.chat_template_kwargs, e.kind
                self.discover_harness = e.harness.model_dump() if e.harness else None
            e = m.engine("embedder")
            if e:
                self.embed_dim = e.dim
                if e.kind == "hash":
                    self.embed_provider = "hash"
                else:
                    self.embed_provider, self.embed_model, self.embed_base_url = "openai", e.model, e.base_url
                    self.embed_key_env = e.key_env
            e = m.engine("categorizer")
            if e and e.kind != "none":
                self.decision_kind, self.decision_name = e.kind, e.identity
                self.decision_url = e.base_url if e.kind == "http_systemone" else None
                self.decision_model = e.path
                self.decision_device, self.decision_trust_remote_code = e.device, e.trust_remote_code
                self.decision_key_env = e.key_env if e.kind == "http_systemone" else None
                self.decision_thresholds = e.thresholds.model_dump(exclude_none=True) if e.thresholds else None
        if "OWLER_LLM_MODEL" in os.environ:
            self.llm_model = os.environ["OWLER_LLM_MODEL"]
        if "OWLER_DISCOVER_MODEL" in os.environ:
            self.discover_model = os.environ["OWLER_DISCOVER_MODEL"]
        if "OWLER_LLM_JSON" in os.environ:
            self.llm_json = os.environ["OWLER_LLM_JSON"]
        if "OWLER_DEVICE" in os.environ:
            self.decision_device = os.environ["OWLER_DEVICE"]
        for k, v in self.overrides.items():
            setattr(self, k, v)
        if "decision_model" in self.overrides and self.overrides["decision_model"] is None:
            self.decision_kind = "none"                       # `owler init --decision-model none` (also older stores)
        # offline fallbacks: nothing here names a server, a model or a path
        if self.embed_provider == "omlx":
            self.embed_provider = "openai"                     # old name for the same OpenAI-compatible client
        if self.embed_provider is None:
            self.embed_provider = "hash"
        if self.embed_dim is None:
            self.embed_dim = OFFLINE_EMBED_DIM
        self.llm_json = self.llm_json or "schema"
        self.decision_kind = self.decision_kind or "none"
        self.decision_device = self.decision_device or "auto"
        self.decision_trust_remote_code = bool(self.decision_trust_remote_code)
        if self.llm_json not in ("schema", "free"):
            raise ValueError(f"llm_json must be 'schema' or 'free', got {self.llm_json!r}")
        if self.embed_provider not in ("openai", "hash"):
            raise ValueError(f"embed_provider must be 'openai' or 'hash', got {self.embed_provider!r}")
        if self.embed_provider == "openai" and not (self.embed_base_url and self.embed_model):
            raise ValueError("embed_provider 'openai' needs embed_base_url and embed_model (from the models profile)")
        if self.s1_overflow not in ("window", "truncate"):
            raise ValueError(f"s1_overflow must be 'window' or 'truncate', got {self.s1_overflow!r}")
        if self.s1_max_chars < 500 or self.triage_max_chars < 200:
            raise ValueError("s1_max_chars must be >= 500 and triage_max_chars >= 200")

    @property
    def categorizer_configured(self) -> bool:
        return self.decision_kind != "none"

    @property
    def support_min(self) -> float:
        """Engine-wide value (no schema override): store, else the categorizer engine's, else the default."""
        from .thresholds import effective
        return effective(self, None, "support_min").value

    @property
    def triage_min(self) -> float:
        from .thresholds import effective
        return effective(self, None, "triage_min").value

    def for_role(self, role: str) -> Config:
        """A copy whose S1 fields (`llm_*`) hold another chat role's engine, so one extractor class serves both
        roles. Only `s1_discoverer` exists today; unbound, it falls back to `s1_extractor` (the same config)."""
        import copy
        if role == "s1_extractor" or not self.discover_model:
            return self
        if role != "s1_discoverer":
            raise ValueError(f"no chat role {role!r}")
        c = copy.copy(self)
        c.llm_model = self.discover_model
        c.llm_base_url = self.discover_base_url or self.llm_base_url
        c.llm_json = self.discover_json or self.llm_json
        c.llm_key_env = self.discover_key_env or self.llm_key_env
        c.llm_template_kwargs = self.discover_template_kwargs
        c.llm_kind = self.discover_kind or self.llm_kind
        c.llm_harness = self.discover_harness if self.discover_kind else self.llm_harness
        return c

    @staticmethod
    def key(env_name: str | None) -> str | None:
        """The API key held in `env_name` (each engine names its own; default OWLER_LLM_KEY)."""
        return os.environ.get(env_name or "OWLER_LLM_KEY")

    @property
    def llm_key(self) -> str | None:
        return self.key(self.llm_key_env)

    @property
    def db_path(self) -> Path:
        return self.home / "owler.db"

    @property
    def sources_dir(self) -> Path:
        return self.home / "sources"

    @property
    def proposals_path(self) -> Path:
        return self.home / "proposals.jsonl"

    def save(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        d = asdict(self)
        d["home"] = str(self.home.resolve())
        d["domain"] = str(Path(self.domain).resolve())     # absolute: the store opens the same way from any folder
        if self.models_file:
            d["models_file"] = str(Path(self.models_file).resolve())
        (self.home / "config.json").write_text(json.dumps(d, indent=2))

    @classmethod
    def load(cls, home: Path | str = ".owler", domain: Path | str | None = None) -> Config:
        home = Path(home)
        f = home / "config.json"
        cfg = cls(home=home)
        if f.exists():
            d = json.loads(f.read_text())
            t = Thresholds(**d.pop("thresholds", {}))
            from .paths import resolve_saved_domain
            d["home"], d["domain"] = Path(d["home"]), resolve_saved_domain(Path(d["domain"]))
            for k in (*cls._DERIVED, "roles", "llm_key_env"):
                d.pop(k, None)              # derived from the models profile (+ overrides) on every load, never stale
            cfg = cls(**d, thresholds=t)
            cfg.home = home
        if domain is not None:
            cfg.domain = Path(domain)
        return cfg
