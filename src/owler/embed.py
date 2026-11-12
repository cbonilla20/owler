"""Embedding providers: any OpenAI-compatible /embeddings endpoint (from the models profile), or deterministic hashing."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from .config import Config
from .roles import auth_headers


class Embedder(Protocol):
    dim: int
    ident: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Char n-gram hashing. No model; reproducible; only matches surface-similar strings."""

    def __init__(self, dim: int = 256):
        self.dim, self.ident = dim, f"hash-{dim}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self.dim
            s = f" {re.sub(r'[^a-z0-9]+', ' ', t.lower()).strip()} "
            for n in (2, 3, 4):
                for i in range(len(s) - n + 1):
                    h = int.from_bytes(hashlib.blake2b(s[i : i + n].encode(), digest_size=4).digest(), "big")
                    v[h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


class OpenAIEmbedder:
    def __init__(self, cfg: Config):
        self.cfg, self.dim, self.ident = cfg, cfg.embed_dim, cfg.embed_model
        h = auth_headers(cfg.key(cfg.embed_key_env), cfg.embed_base_url)
        self.client = httpx.Client(base_url=cfg.embed_base_url, headers=h, timeout=60)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        r = self.client.post("/embeddings", json={"model": self.cfg.embed_model, "input": texts})
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        vecs = [d["embedding"] for d in data]
        if vecs and len(vecs[0]) != self.dim:
            raise RuntimeError(f"embedding dim {len(vecs[0])} != configured {self.dim}")
        return vecs


def make_embedder(cfg: Config) -> Embedder:
    if cfg.embed_provider == "hash":
        return HashEmbedder(cfg.embed_dim)
    return OpenAIEmbedder(cfg)


OmlxEmbedder = OpenAIEmbedder     # old name
