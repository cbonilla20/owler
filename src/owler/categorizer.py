"""System 1 categorizer: Decision-2.0-Sol-2B (choice / yes-no / score with probabilities).

Needs torch + transformers>=5.17 (regular dependencies). Without them, callers get
`NullCategorizer` and every categorizer-dependent step is reported as skipped (no silent fallback).
"""

from __future__ import annotations

import sys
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
            dev = "mps" if torch.backends.mps.is_available() else "cpu"
        model = AutoModel.from_pretrained(self.model_path, trust_remote_code=self.trust)
        if dev != "cpu":
            try:
                model = model.to(dev)
            except Exception as e:   # fall back loudly, never silently
                print(f"[owler] could not move the decision model to {dev} ({type(e).__name__}); using cpu", file=sys.stderr)
                dev = "cpu"
        self.model, self.device = model, dev
        print(f"[owler] decision model loaded on {dev}", file=sys.stderr)

    def decide(self, state: str, questions: dict) -> dict:
        if self.model is None:
            self._load()
        return self.model.system_one(state=state, questions=questions)["answers"]


def make_categorizer(model_path: str | None, device: str = "auto", trust_remote_code: bool = False) -> Categorizer:
    if not model_path:
        return NullCategorizer()
    import importlib.util
    from pathlib import Path

    if importlib.util.find_spec("transformers") is None or importlib.util.find_spec("torch") is None:
        print("[owler] categorizer unavailable (torch/transformers missing); run `uv sync`", file=sys.stderr)
        return NullCategorizer()
    if not (Path(model_path) / "decision_head.safetensors").exists():
        print(f"[owler] categorizer unavailable (no model at {model_path})", file=sys.stderr)
        return NullCategorizer()
    return DecisionModelCategorizer(model_path, device, trust_remote_code)


def yes_prob(answer: dict) -> float:
    """P(yes) from a yes/no ('noul') answer."""
    return float(answer["noul"])


class CachingCategorizer:
    """Record/replay wrapper: decisions are cached in the llm_cache table (key prefix 'dm:')."""

    def __init__(self, inner: Categorizer | None, conn, live: bool = False, replay_only: bool = False):
        self.inner, self.conn, self.live, self.replay_only = inner, conn, live, replay_only
        self.available = bool(inner and inner.available) or replay_only
        self.hits = self.calls = 0

    def decide(self, state: str, questions: dict) -> dict:
        import hashlib
        import json

        key = "dm:" + hashlib.sha256(json.dumps([state, questions], sort_keys=True).encode()).hexdigest()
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
