"""Runtime configuration. The API key is read from the environment, never written to disk."""

from __future__ import annotations

import json
import os
from dataclasses import MISSING, asdict, dataclass, field, fields
from pathlib import Path


@dataclass
class Thresholds:
    merge_auto: float = 0.95      # embedding similarity for auto-merge (also needs alias token overlap)
    merge_propose: float = 0.80   # below this: new entity; between: merge proposal
    s1_min_quote_len: int = 8
    support_min: float = 0.5      # categorizer P(yes) that the quote supports the fact
    triage_min: float = 0.70      # categorizer probability to accept a triage observation


@dataclass
class Config:
    home: Path = Path(".owler")
    domain: Path = Path("domain")
    namespace: str = "default"
    llm_base_url: str = "http://localhost:8999/v1"
    llm_model: str = "NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e"
    llm_json: str = "schema"              # "schema" | "free" (reasoning models)
    discover_base_url: str | None = None  # s1_discoverer role (`ingest --discover`); None = same as s1_extractor
    discover_model: str | None = None
    discover_json: str | None = None
    embed_base_url: str = "http://localhost:8999/v1"
    embed_provider: str = "omlx"          # "omlx" | "hash"
    embed_model: str = "embeddinggemma-2"
    embed_dim: int = 768
    decision_model: str | None = "~/.omlx/models/vllm-sr/Decision-2.0-Sol-2B"
    decision_trust_remote_code: bool = False   # the Sol model ships its own modeling code; opt-in per engine
    decision_device: str = "auto"         # auto = mps when available, else cpu
    thresholds: Thresholds = field(default_factory=Thresholds)
    # Input limits. Text past a limit is never dropped silently: it is windowed or counted and reported per run.
    s1_max_chars: int = 3500              # characters of one chunk sent to the S1 extractor per call
    s1_overflow: str = "window"           # "window" = overlapping windows, nothing lost | "truncate" = head only
    triage_max_chars: int = 2000          # characters of an issue sent to the triage classifier (head only)
    roles: dict = field(default_factory=dict)   # role -> engine name, filled from models.yaml (informational)
    overrides: dict = field(default_factory=dict)   # explicit `owler init --flag` values; they beat models.yaml

    _DERIVED = ("llm_base_url", "llm_model", "llm_json", "discover_base_url", "discover_model", "discover_json",
                "embed_base_url", "embed_provider", "embed_model",
                "embed_dim", "decision_model", "decision_device", "decision_trust_remote_code")

    def __post_init__(self) -> None:
        # a value passed to the constructor that differs from the dataclass default is an explicit override
        for f in fields(self):
            if f.name in self._DERIVED and f.default is not MISSING and getattr(self, f.name) != f.default:
                self.overrides.setdefault(f.name, getattr(self, f.name))
        self.apply_models()

    def override(self, **kw) -> None:
        """Set values that beat models.yaml and survive save/load (used by tests, demo and smoke)."""
        self.overrides.update(kw)
        self.apply_models()

    def apply_models(self) -> None:
        """Resolve roles from models.yaml into the flat fields the rest of the code reads. Env wins over the file."""
        from .roles import load_models

        m = load_models()
        if m is not None:
            self.roles = dict(m.roles)
            e = m.engine("s1_extractor")
            if e:
                self.llm_base_url, self.llm_model, self.llm_json = e.base_url, e.model, e.json_mode
            e = m.engine("s1_discoverer")
            if e:
                self.discover_base_url, self.discover_model, self.discover_json = e.base_url, e.model, e.json_mode
            e = m.engine("embedder")
            if e:
                self.embed_dim = e.dim
                if e.kind == "hash":
                    self.embed_provider = "hash"
                else:
                    self.embed_provider, self.embed_model, self.embed_base_url = "omlx", e.model, e.base_url
            e = m.engine("categorizer")
            if e:
                self.decision_model = e.path if e.kind == "transformers_classifier" else None
                self.decision_device = e.device
                self.decision_trust_remote_code = e.trust_remote_code
        if "OWLER_LLM_MODEL" in os.environ:
            self.llm_model = os.environ["OWLER_LLM_MODEL"]
        if "OWLER_DISCOVER_MODEL" in os.environ:
            self.discover_model = os.environ["OWLER_DISCOVER_MODEL"]
        if "OWLER_LLM_JSON" in os.environ:
            self.llm_json = os.environ["OWLER_LLM_JSON"]
        if "OWLER_DEVICE" in os.environ:
            self.decision_device = os.environ["OWLER_DEVICE"]
        for k, v in self.overrides.items():          # precedence: defaults < models.yaml < env < explicit overrides
            setattr(self, k, v)
        if self.llm_json not in ("schema", "free"):
            raise ValueError(f"llm_json must be 'schema' or 'free', got {self.llm_json!r}")
        if self.s1_overflow not in ("window", "truncate"):
            raise ValueError(f"s1_overflow must be 'window' or 'truncate', got {self.s1_overflow!r}")
        if self.s1_max_chars < 500 or self.triage_max_chars < 200:
            raise ValueError("s1_max_chars must be >= 500 and triage_max_chars >= 200")

    @property
    def llm_key(self) -> str | None:
        return os.environ.get("OWLER_LLM_KEY")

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
            for k in ("llm_base_url", "llm_model", "llm_json", "discover_base_url", "discover_model", "discover_json",
                      "embed_base_url", "embed_provider", "embed_model",
                      "embed_dim", "decision_model", "decision_device", "decision_trust_remote_code", "roles"):
                d.pop(k, None)              # derived from models.yaml (+ overrides) on every load, never stale
            cfg = cls(**d, thresholds=t)
            cfg.home = home
        if domain is not None:
            cfg.domain = Path(domain)
        return cfg
