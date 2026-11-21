"""Every threshold the engine uses, resolved in one place, each with where its value came from (roadmap step 15).

Precedence, highest first:
1. `schema.yaml`: per predicate (`support_min`, decision 64) or per class (`merge: {propose, auto}`, decision 55);
2. the store's `config.json` (`thresholds`, set by `owler init` or a test);
3. the categorizer engine in the models profile (`thresholds: {support_min, triage_min}`, decision 52e);
4. the built-in default below.
Each level only applies to the thresholds it can set; `doctor`, `report` and the dashboard print the result.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .schema import Schema

DEFAULTS = {
    "support_min": 0.5,        # categorizer P(yes) that the quote supports an S1 fact
    "triage_min": 0.70,        # categorizer probability to accept a triage observation
    "merge_propose": 0.80,     # embedding similarity: below it a new entity, from it a merge proposal
    "merge_auto": 0.95,        # embedding similarity for an automatic join (also needs alias token overlap)
    "s1_min_quote_len": 8,     # characters an S1 quote needs ("a" or "the" would ground anywhere)
    "merge_same_min": 0.95,    # consolidate: categorizer P(same thing) to accept a merge the name rules leave open
    "merge_different_max": 0.30,  # consolidate: at or below it the categorizer rejects the merge (decision 106)
}
PROFILE_KEYS = ("support_min", "triage_min")         # what a categorizer engine may set
PER_PREDICATE = ("support_min",)
PER_CLASS = {"merge_propose": "propose", "merge_auto": "auto"}


@dataclass(frozen=True)
class Effective:
    name: str
    value: float
    source: str                 # "schema.yaml predicate affects", "store config.json", "models profile (sol_mlx)", "default"

    def as_dict(self) -> dict:
        return {"name": self.name, "value": self.value, "source": self.source}


def effective(cfg: Config, schema: Schema | None, name: str, *, predicate: str | None = None,
              cls: str | None = None) -> Effective:
    if name not in DEFAULTS:
        raise KeyError(f"unknown threshold {name!r}; known: {list(DEFAULTS)}")
    if schema is not None and predicate and name in PER_PREDICATE:
        d = schema.predicates.get(predicate)
        v = getattr(d, name, None) if d else None
        if v is not None:
            return Effective(name, v, f"schema.yaml predicate {predicate}")
    if schema is not None and cls and name in PER_CLASS:
        c = schema.classes.get(cls)
        v = getattr(c.merge, PER_CLASS[name], None) if (c and c.merge) else None
        if v is not None:
            return Effective(name, v, f"schema.yaml class {cls}")
    v = getattr(cfg.thresholds, name, None)
    if v is not None and (name in PROFILE_KEYS or v != DEFAULTS[name]):
        return Effective(name, v, "store config.json")
    if name in PROFILE_KEYS and name in (cfg.decision_thresholds or {}):
        return Effective(name, cfg.decision_thresholds[name], f"models profile ({cfg.roles.get('categorizer', 'categorizer')})")
    return Effective(name, DEFAULTS[name], "default")


def table(cfg: Config, schema: Schema | None) -> dict:
    """Global values and every schema override, for `doctor`, `report` and the dashboard."""
    out = {"global": [effective(cfg, None, n).as_dict() for n in DEFAULTS], "overrides": []}
    if schema is not None:
        for p, d in schema.predicates.items():
            if d.support_min is not None:
                out["overrides"].append(effective(cfg, schema, "support_min", predicate=p).as_dict() | {"predicate": p})
        for c, d in schema.classes.items():
            for name, attr in PER_CLASS.items():
                if d.merge and getattr(d.merge, attr, None) is not None:
                    out["overrides"].append(effective(cfg, schema, name, cls=c).as_dict() | {"class": c})
    return out


def describe(t: dict) -> str:
    """One line: `support_min=0.5 (models profile (sol_mlx)), ...; overrides: support_min[definition]=0.9`."""
    g = ", ".join(f"{e['name']}={e['value']} ({e['source']})" for e in t["global"])
    o = ", ".join(f"{e['name']}[{e.get('predicate') or e.get('class')}]={e['value']}" for e in t["overrides"])
    return g + (f"; schema overrides: {o}" if o else "")
