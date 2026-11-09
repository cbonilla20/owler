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

KINDS = ("openai_chat", "openai_embeddings", "hash", "transformers_classifier", "none")
ROLE_KINDS = {
    "s1_extractor": ("openai_chat",),
    "s1_discoverer": ("openai_chat",),       # `ingest --discover`; falls back to s1_extractor when unbound
    "embedder": ("openai_embeddings", "hash"),
    "categorizer": ("transformers_classifier", "none"),
}


class EngineSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["openai_chat", "openai_embeddings", "hash", "transformers_classifier", "none"]
    base_url: str | None = None
    model: str | None = None
    json_mode: Literal["schema", "free"] = "schema"
    dim: int | None = None
    path: str | None = None
    device: Literal["auto", "mps", "cpu"] = "auto"
    trust_remote_code: bool = False   # executes Python shipped inside the model folder; opt in per engine

    @model_validator(mode="after")
    def _needs(self):
        need = {"openai_chat": ("base_url", "model"), "openai_embeddings": ("base_url", "model", "dim"),
                "hash": ("dim",), "transformers_classifier": ("path",), "none": ()}[self.kind]
        for f in need:
            if getattr(self, f) is None:
                raise ValueError(f"engine kind {self.kind!r} needs {f!r}")
        return self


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


def find_models_file() -> Path | None:
    env = os.environ.get("OWLER_MODELS")
    if env:
        p = Path(env)
        if not p.exists():
            raise FileNotFoundError(f"OWLER_MODELS points to {p}, which does not exist")
        return p
    from .paths import models_candidates
    for p in models_candidates():          # ~/.config/owler, then a source checkout; the current folder is not trusted
        if p.exists():
            return p
    return None


def load_models(path: Path | None = None) -> ModelsFile | None:
    path = path or find_models_file()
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
