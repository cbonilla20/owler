"""System 1 categorizer: a System One model (choice / yes-no / score questions answered with probabilities).

Owler talks to it through `Categorizer.decide(state, questions)`. Where the model runs is configuration, not code
(decision 52). Engine kinds:
- `http_systemone` (default in the shipped profiles): POST {state, questions} to `<base_url>/systemone`. Any server
  with that API works, e.g. the `mlx_decision.py` runner of the 4-bit MLX conversion or a vLLM Semantic Router
  deployment. Owler then needs no torch, transformers or mlx.
- `mlx_classifier` (extra `owler[mlx]`): the 4-bit MLX conversion loaded in-process (Apple Silicon).
- `transformers_classifier` (extra `owler[torch]`): the original float32 model loaded in-process (cpu, cuda, mps).
The in-process kinds execute Python shipped in the model folder, so they need `trust_remote_code: true`. When a
categorizer cannot load, callers get `NullCategorizer` and every categorizer-dependent step is reported as skipped.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol


class Categorizer(Protocol):
    available: bool

    def decide(self, state: str, questions: dict) -> dict: ...


class NullCategorizer:
    available = False

    def decide(self, state: str, questions: dict) -> dict:
        raise RuntimeError("categorizer not available")


class DecisionModelCategorizer:
    """Loads the model on first use, so cached/replayed runs never pay the ~9 s load."""

    available = True

    def __init__(self, model_path: str, device: str = "auto", trust_remote_code: bool = False):
        self.model_path, self.device, self.trust, self.model = model_path, device, trust_remote_code, None

    def _load(self):
        import os
        os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        from transformers import AutoModel
        from transformers.utils import logging as hf_logging

        hf_logging.disable_progress_bar()
        hf_logging.set_verbosity_error()
        import torch

        dev = self.device
        if dev == "auto":
            dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
        model = AutoModel.from_pretrained(self.model_path, trust_remote_code=self.trust)
        if dev != "cpu":
            try:
                model = model.to(dev)
            except Exception as e:  # noqa: BLE001 - device back-ends raise many types; fall back to cpu loudly
                print(f"[owler] could not move the decision model to {dev} ({type(e).__name__}); using cpu", file=sys.stderr)
                dev = "cpu"
        self.model, self.device = model, dev
        print(f"[owler] decision model loaded on {dev}", file=sys.stderr)

    def decide(self, state: str, questions: dict) -> dict:
        if self.model is None:
            self._load()
        return self.model.system_one(state=state, questions=questions)["answers"]


class MLXDecisionCategorizer:
    """The 4-bit MLX conversion, through the `mlx_decision.py` runner shipped in the model folder.

    Loads on first use (~1.3 s). The runner shares the token prefix of the questions about one state (its default):
    several times faster on multi-question chunks, deterministic, but near-tie answers can differ from the exact path.
    """

    available = True

    def __init__(self, model_path: str):
        self.model_path, self.model = model_path, None

    def _load(self):
        import importlib.util
        import os

        os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")          # the runner only downloads for a Hub id; never let it
        from .categorizer_server_mlx import apply_memory_policy
        apply_memory_policy()                                    # bounded MLX cache (decision 107)
        root = Path(self.model_path)
        spec = importlib.util.spec_from_file_location("owler_mlx_decision", root / "mlx_decision.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.model = mod.MLXDecision(root / "decision", root)    # local folders only: no network
        print(f"[owler] decision model loaded ({self.model.name}, mlx)", file=sys.stderr)

    def decide(self, state: str, questions: dict) -> dict:
        if self.model is None:
            self._load()
        from .categorizer_server_mlx import release
        try:
            answers, _tokens = self.model.system_one(state, questions)
        finally:
            release()                                            # cached Metal buffers back to the system
        return answers


class HTTPSystemOneCategorizer:
    """A System One server: POST <base_url>/systemone {model, state, questions} -> {model, answers}.

    The server must report the configured model name, so answers cached under one name never come from another model.
    """

    available = True

    def __init__(self, base_url: str, model: str, key: str | None = None, timeout: float = 300):
        import httpx

        from .roles import auth_headers
        self.base_url, self.model = base_url.rstrip("/"), model
        self.client = httpx.Client(base_url=self.base_url, headers=auth_headers(key, base_url), timeout=timeout)

    def decide(self, state: str, questions: dict) -> dict:
        r = self.client.post("/systemone", json={"model": self.model, "state": state, "questions": questions})
        r.raise_for_status()
        out = r.json()
        served = out.get("model")
        if served is not None and served != self.model:
            raise RuntimeError(f"categorizer server at {self.base_url} runs {served!r}, but the models profile says "
                               f"{self.model!r}; fix the profile or the server")
        return out["answers"]


def model_files_problem(model_path: str, kind: str) -> str | None:
    """Why `model_path` is not a usable `kind` model folder, or None when it is."""
    root = Path(model_path)
    if kind == "mlx_classifier":
        need = [root / "mlx_decision.py", root / "config.json", root / "decision" / "decision_head.safetensors"]
    else:
        need = [root / "decision_head.safetensors"]
    missing = [str(p.relative_to(root)) for p in need if not p.exists()]
    return f"{kind} files missing in {model_path}: {', '.join(missing)}" if missing else None


def make_categorizer(cfg) -> Categorizer:
    """The categorizer the models profile binds to the `categorizer` role (NullCategorizer when none or unusable)."""
    kind = cfg.decision_kind
    if kind == "none":
        return NullCategorizer()
    if kind == "http_systemone":
        return HTTPSystemOneCategorizer(cfg.decision_url, cfg.decision_name, cfg.key(cfg.decision_key_env))
    import importlib.util

    extra = "mlx" if kind == "mlx_classifier" else "torch"
    mods = ["torch", "transformers"] + (["mlx", "mlx_lm"] if kind == "mlx_classifier" else [])
    missing = [m for m in mods if importlib.util.find_spec(m) is None]
    if missing:
        print(f"[owler] categorizer unavailable ({', '.join(missing)} missing): install the extra "
              f"`owler[{extra}]` (uv sync --extra {extra}) or serve the model and use kind http_systemone", file=sys.stderr)
        return NullCategorizer()
    problem = model_files_problem(cfg.decision_model, kind)
    if problem:
        print(f"[owler] categorizer unavailable ({problem})", file=sys.stderr)
        return NullCategorizer()
    if not cfg.decision_trust_remote_code:
        print(f"[owler] categorizer unavailable ({kind} runs Python from the model folder; set trust_remote_code: true "
              "on its engine in the models profile after reading that code)", file=sys.stderr)
        return NullCategorizer()
    if kind == "mlx_classifier":
        return MLXDecisionCategorizer(cfg.decision_model)
    return DecisionModelCategorizer(cfg.decision_model, cfg.decision_device, True)


def yes_prob(answer: dict) -> float:
    """P(yes) from a yes/no ('noul') answer."""
    return float(answer["noul"])


class CachingCategorizer:
    """Record/replay wrapper: decisions are cached in the llm_cache table (key prefix 'dm:').

    The key includes `model` (the model folder name), so answers recorded with one categorizer are never replayed
    for another (as decision 13 does for S1).
    """

    def __init__(self, inner: Categorizer | None, conn, live: bool = False, replay_only: bool = False,
                 model: str = ""):
        self.inner, self.conn, self.live, self.replay_only, self.model = inner, conn, live, replay_only, model
        self.available = bool(inner and inner.available) or replay_only
        self.hits = self.calls = 0

    def decide(self, state: str, questions: dict) -> dict:
        import hashlib
        import json

        key = "dm:" + hashlib.sha256(json.dumps([self.model, state, questions], sort_keys=True).encode()).hexdigest()
        if not self.live:
            row = self.conn.execute("SELECT response FROM llm_cache WHERE key=?", (key,)).fetchone()
            if row:
                self.hits += 1
                return json.loads(row["response"])
        if self.replay_only or not (self.inner and self.inner.available):
            raise RuntimeError(f"no cached categorizer answer for key {key[:15]} (replay-only mode)")
        self.calls += 1
        out = self.inner.decide(state, questions)
        self.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (key, json.dumps(out)))
        return out
