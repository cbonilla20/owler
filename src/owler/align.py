"""Entity resolution: exact key -> normalised alias -> embedding (auto / propose / new)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .config import Config
from .embed import Embedder
from .schema import Schema
from .thresholds import effective

_SUFFIX = {"inc", "corp", "corporation", "ltd", "llc", "co", "company", "gmbh", "sa", "plc"}


def norm_alias(s: str) -> str:
    toks = [t for t in re.sub(r"[^a-z0-9#\-]+", " ", s.lower()).split() if t]
    while len(toks) > 1 and toks[-1] in _SUFFIX:
        toks.pop()
    return " ".join(toks)


def _tok_overlap(a: str, b: str) -> float:
    A, B = set(a.split()), set(b.split())
    return len(A & B) / max(1, len(A | B))


# A name that is code, not prose: snake_case, a path, a call. Two different ones name two different things by
# construction (`g_web` vs `g_mem`); embeddings rate them close because they share shape and vocabulary.
_IDENT = re.compile(r"_|/|\\|\(\)")


def is_identifier(name: str) -> bool:
    return bool(_IDENT.search(name))


def words(name: str) -> list[str]:
    """Lower-case words of a name, camelCase and dotted names split: `OverviewTab` -> overview tab,
    `App.tsx` -> app tsx, `PostgreSQL` -> postgre sql."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    return re.sub(r"[^a-z0-9#]+", " ", name.lower()).split()


def siblings(a: str, b: str) -> bool:
    """True when two names are distinct members of one family: each has a word the other lacks and those words are
    not spellings of each other ("Quality Screener" vs "Momentum Screener", `OverviewTab` vs `TrendsTab`; not
    "Postgres" vs "PostgreSQL", nor "DuckDB" vs "DuckDB store")."""
    A, B = words(a), words(b)
    only_a, only_b = [t for t in A if t not in B], [t for t in B if t not in A]
    if not only_a or not only_b:
        return False
    return SequenceMatcher(None, "".join(only_a), "".join(only_b)).ratio() < 0.6


@dataclass
class Resolution:
    entity_id: str | None       # None => create a new entity
    how: str                    # key | alias | embedding | new | propose_new
    similarity: float | None = None
    vector: list[float] | None = None
    near_id: str | None = None  # for a merge proposal
    key: str | None = None
    label: str = ""


class Resolver:
    def __init__(self, conn, cfg: Config, schema: Schema, embedder: Embedder):
        self.conn, self.cfg, self.schema, self.embedder = conn, cfg, schema, embedder
        self._vec_cache: dict[str, list[float]] = {}

    def vector(self, label: str) -> list[float]:
        if label not in self._vec_cache:
            self._vec_cache[label] = self.embedder.embed([label])[0]
        return self._vec_cache[label]

    def resolve(self, cls: str, key: str | None, label: str | None) -> Resolution:
        ns = self.cfg.namespace
        label = label or key or ""
        if key:
            key = self.schema.normalize_key(cls, key) or key
        else:  # a label that is itself a key
            key = self.schema.normalize_key(cls, label)
        if key:
            row = self.conn.execute(
                "SELECT id FROM entity WHERE namespace=? AND class=? AND canonical_key=?", (ns, cls, key)
            ).fetchone()
            return Resolution(row["id"] if row else None, "key" if row else "new", 1.0 if row else None,
                              key=key, label=label)
        n = norm_alias(label)
        rows = self.conn.execute(
            "SELECT DISTINCT e.id FROM alias a JOIN entity e ON e.id=a.entity_id "
            "WHERE e.namespace=? AND e.class=? AND a.norm=?", (ns, cls, n)).fetchall()
        if len(rows) == 1:
            return Resolution(rows[0]["id"], "alias", 1.0, label=label)
        vec = self.vector(label)
        policy = self.schema.classes[cls].merge
        if not policy.embedding or is_identifier(label):
            return Resolution(None, "new", None, vec, label=label)
        best_id, best_sim, best_norm = None, 0.0, ""
        for r in self.conn.execute(
            f"SELECT id, label, array_cosine_distance(embedding, CAST(? AS FLOAT[{self.embedder.dim}])) AS d "
            "FROM entity WHERE namespace=? AND class=? AND embedding IS NOT NULL ORDER BY d LIMIT 10",
            (vec, self.cfg.namespace, cls)).fetchall():
            sim = 1.0 - r["d"]
            if sim > best_sim and not is_identifier(r["label"]) and not siblings(label, r["label"]):
                best_id, best_sim, best_norm = r["id"], sim, norm_alias(r["label"])
        auto = effective(self.cfg, self.schema, "merge_auto", cls=cls).value
        propose = effective(self.cfg, self.schema, "merge_propose", cls=cls).value
        if best_id and best_sim >= auto and _tok_overlap(n, best_norm) > 0:
            return Resolution(best_id, "embedding", best_sim, vec, label=label)
        if best_id and best_sim >= propose:
            return Resolution(None, "propose_new", best_sim, vec, near_id=best_id, label=label)
        return Resolution(None, "new", best_sim or None, vec, label=label)
