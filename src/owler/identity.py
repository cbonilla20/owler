"""Names of one thing that no spelling rule can join: the agent stage of `consolidate` (decision 109).

People are the case in point. Git writes one person as `Lucia Vega`, `lucia-vega-acme` and `lvega`;
a document says `Lucia`. The name rules of `sameness` read those as different (`narrower`, `code`) and they are
right to: for components, a longer name is usually a part or a kind. For a class whose names are identities, a
model that sees each name with what the store knows about it does better than any rule.

A class opts in with `merge: {agent: true}` in the schema. `consolidate --apply` then, after the deterministic stages:

1. takes the unkeyed entities of each such class (exactly that class, like `spelling`);
2. gives each a short profile from the store: aliases, the facts it holds, what it reaches through the entities
   that point at it (a person's commits -> their repositories), the dates of its facts, and up to two quotes;
3. asks the agent engine of the models profile (the `s1_extractor` engine when its kind is `agent` with a
   `harness`: the same headless Haiku that extracts) to group the names that are one thing, each group with a
   reason and a confidence. Big classes are cut into blocks of names that share a token or a name fragment;
4. merges `high` groups through `review.accept` (into the member whose name reads as a full name, then the one with
   the most facts; aliases kept), and queues `medium` groups as pending merge proposals for a person.

Answers are cached in `llm_cache` (key `id:` + hash of model and prompt), so a rerun or `--replay-only` store replays
them, and each call is logged to `<home>/agent-runs/consolidate-run-log.jsonl` with tokens and cost. Without an agent
engine the stage is skipped and the summary says so.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from pathlib import Path

from . import sameness

ACTOR = "consolidate"
def _cur(t: str = "") -> str:
    """Current facts only (no time travel here). `t`: the table alias."""
    p = f"{t}." if t else ""
    return f"{p}status='accepted' AND {p}retracted_at IS NULL"

MAX_NAMES = 200          # names per call; a bigger class is cut into blocks

SYSTEM = """\
You resolve identities in a knowledge graph. The user message is a JSON list with one item; its "user" text lists
entities of ONE class, each as `[id] "name"` followed by what the graph knows about it (aliases, facts, what it
reaches through related records, dates, quotes).

Group the entities that are the SAME real-world {cls} written in different ways: a full name and a handle or login
(`Lucia Vega` / `lucia-vega-acme` / `lvega`), a first name alone when the context leaves one candidate, an
account name with a company suffix, a misspelling. Use the context as evidence: the same repositories, modules or
periods, the same email user, the same role. Do NOT group two names only because they share a first name, a common
surname or a company suffix; different people often share those. Bots and generic accounts (`GitHub Action`,
`Ubuntu`, `admin`) are not people: never group them.

For each group give the ids (two or more; an id in at most one group), a confidence and a one-sentence reason that
cites the evidence. "high": the names alone or names plus context leave no reasonable doubt. "medium": likely, but
a person should confirm. Leave out anything weaker. Reply with ONE JSON object mapping the item's "key" to
{{"groups": [{{"ids": [...], "confidence": "high"|"medium", "reason": "..."}}]}}, and nothing else; {{"groups": []}}
when no names belong together.
"""

ITEM_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["groups"],
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["ids", "confidence", "reason"],
        "properties": {"ids": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                       "confidence": {"enum": ["high", "medium"]},
                       "reason": {"type": "string"}}}}}}


def agent_classes(schema) -> list[str]:
    return sorted(c for c, d in schema.classes.items() if d.merge.agent)


def available(cfg) -> bool:
    return cfg.llm_kind == "agent" and bool(cfg.llm_harness) and bool(cfg.llm_model)


# ---- profiles ---------------------------------------------------------------------------------------------------
def profile(eng, eid: str, label: str) -> list[str]:
    """A few lines on what the store knows about one entity; read-only, current facts only."""
    c, out = eng.conn, []
    al = [r["raw"] for r in c.execute("SELECT DISTINCT raw FROM alias WHERE entity_id=? ORDER BY raw LIMIT 6",
                                      (eid,)).fetchall() if r["raw"] != label]
    if al:
        out.append("aliases: " + "; ".join(al))
    facts = c.execute(
        f"""SELECT a.predicate p, CASE WHEN a.object_is_entity THEN o.label ELSE a.object END v, count(*) n
            FROM assertion a LEFT JOIN entity o ON a.object_is_entity AND o.id=a.object
            WHERE a.subject=? AND {_cur('a')} GROUP BY 1, 2 ORDER BY n DESC, 1, 2 LIMIT 6""", (eid,)).fetchall()
    for f in facts:
        out.append(f"{f['p']}: {str(f['v'])[:80]}" + (f" (x{f['n']})" if f["n"] > 1 else ""))
    inc = c.execute(
        f"""SELECT a.predicate p, s.class k, count(*) n FROM assertion a JOIN entity s ON s.id=a.subject
            WHERE a.object_is_entity AND a.object=? AND {_cur('a')} GROUP BY 1, 2 ORDER BY n DESC LIMIT 4""",
        (eid,)).fetchall()
    for i in inc:
        line = f"{i['n']} {i['k']} -> {i['p']} it"
        hop = c.execute(
            f"""SELECT b.predicate p, o.label v, count(*) n
                FROM assertion a JOIN entity s ON s.id=a.subject AND s.class=?
                JOIN assertion b ON b.subject=a.subject AND b.object_is_entity AND b.object<>? AND {_cur('b')}
                JOIN entity o ON o.id=b.object
                WHERE a.object_is_entity AND a.object=? AND a.predicate=? AND {_cur('a')}
                GROUP BY 1, 2 ORDER BY n DESC LIMIT 4""", (i["k"], eid, eid, i["p"])).fetchall()
        if hop:
            line += "; through them: " + ", ".join(f"{h['p']} {h['v']} ({h['n']})" for h in hop)
        out.append(line)
    d = c.execute(
        f"""SELECT min(valid_from) a, max(valid_from) b FROM assertion
            WHERE (subject=? OR (object_is_entity AND object=?)) AND {_cur()} AND valid_from IS NOT NULL""",
        (eid, eid)).fetchone()
    if d and d["a"]:
        out.append(f"dates: {d['a'][:10]} .. {d['b'][:10]}")
    qs = c.execute(
        f"""SELECT DISTINCT ev.quote q FROM assertion a JOIN evidence ev ON ev.assertion_id=a.id
            WHERE (a.subject=? OR (a.object_is_entity AND a.object=?)) AND {_cur('a')} AND length(ev.quote) > ?
            ORDER BY length(ev.quote) LIMIT 2""", (eid, eid, len(label) + 8)).fetchall()
    for q in qs:
        out.append('quote: "' + " ".join(q["q"].split())[:200] + '"')
    return out


# ---- blocks -----------------------------------------------------------------------------------------------------
def _compact(name: str) -> str:
    return re.sub(r"[^a-z]", "", sameness._plain(name).lower())


def blocks(ents: list[dict], size: int = MAX_NAMES) -> list[list[dict]]:
    """All names in one block when they fit; else groups of names linked by a shared token (3+ letters) or by one
    name's token inside the other's letters (`ortega` in `portega`), packed into blocks of at most `size`."""
    if len(ents) <= size:
        return [ents] if len(ents) > 1 else []
    parent = list(range(len(ents)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    toks = [{t for t in sameness.toks(e["label"]) if len(t) >= 3} for e in ents]
    comp = [_compact(e["label"]) for e in ents]
    by_tok = defaultdict(list)
    for i, ts in enumerate(toks):
        for t in ts:
            by_tok[t].append(i)
    for ids in by_tok.values():
        for j in ids[1:]:
            parent[find(j)] = find(ids[0])
    long_toks = [(t, ids) for t, ids in by_tok.items() if len(t) >= 4]
    for i, cp in enumerate(comp):
        for t, ids in long_toks:
            if t in cp:
                parent[find(i)] = find(ids[0])
    groups = defaultdict(list)
    for i, e in enumerate(ents):
        groups[find(i)].append(e)
    out, cur = [], []
    for g in sorted((g for g in groups.values() if len(g) > 1), key=len, reverse=True):
        for k in range(0, len(g), size):        # a group bigger than a block is cut (rare; it loses some pairs)
            part = g[k:k + size]
            if len(cur) + len(part) > size:
                out.append(cur)
                cur = []
            cur += part
    return out + ([cur] if len(cur) > 1 else [])


# ---- the call ---------------------------------------------------------------------------------------------------
def _ask(eng, cls: str, block: list[dict], ids: dict[str, dict], log: Path) -> tuple[dict | None, str]:
    from .harness import Task, check_answers, load_harness
    cfg = eng.cfg
    lines = []
    for sid, e in ids.items():
        lines.append(f'[{sid}] "{e["label"]}"')
        lines += [f"    {x}" for x in profile(eng, e["id"], e["label"])]
    user = f"Class: {cls}\n\n" + "\n".join(lines)
    system = SYSTEM.replace("{{", "{").replace("}}", "}").replace("{cls}", cls.lower())
    model = (cfg.llm_harness or {}).get("model") or cfg.llm_model
    key = "id:" + hashlib.sha256(json.dumps([model, system, user]).encode()).hexdigest()
    row = eng.conn.execute("SELECT response FROM llm_cache WHERE key=?", (key,)).fetchone()
    if row:
        return json.loads(row["response"]), "cached"
    if eng.llm.replay_only:
        return None, "no cached answer (replay-only)"
    h = cfg.llm_harness
    harness = load_harness(h["name"], model=model, effort=h.get("effort"), timeout=h.get("timeout") or 900,
                           cmd=h.get("cmd"), bare=h.get("bare"))
    task = Task(batch=f"identity-{cls}", model=model, system=system,
                prompt=json.dumps([{"key": "groups", "user": user}], ensure_ascii=False, indent=1),
                keys=["groups"], item_schema=ITEM_SCHEMA, timeout=h.get("timeout") or 900)
    ans, err = None, None
    for _ in range((h.get("retries") or 1) + 1):
        r = harness.answer(task)
        bad = check_answers(task, r.answers) if r.answers is not None and not r.error else []
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(json.dumps({"stage": "consolidate-agent", "class": cls, "names": len(ids), "model": model,
                                "ok": not r.error and not bad and r.answers is not None, "error": r.error,
                                "seconds": round(r.seconds, 1), "usage": r.usage, "cost_usd": r.cost_usd,
                                "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
        if r.answers is not None and not r.error and not bad:
            ans = r.answers["groups"]["groups"]     # the one item, then its list
            break
        err = r.error or "invalid answer"
    if ans is None:
        return None, err or "no answer"
    eng.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (key, json.dumps(ans)))
    return ans, "asked"


def _target(members: list[dict]) -> dict:
    """Merge into the name that reads as a full name (words, not a handle or code), the most complete one (most words
    that are not initials: `Tomas Herrera` over `Tomas H`), then the one with the most facts."""
    def full(e):
        return " " in e["label"].strip() and not sameness.is_code(e["label"])
    return max(members, key=lambda e: (full(e), len([w for w in e["label"].split() if len(w.strip(".")) > 1]),
                                       e["n"], e["label"]))


def run(eng, ents: list[dict], apply: bool) -> dict:
    """The agent stage over `ents` (consolidate's entity rows). Writes only with `apply`."""
    from . import review
    classes = agent_classes(eng.schema)
    if not classes:
        return {}
    if not available(eng.cfg):
        return {"skipped": "no agent engine with a harness in the models profile (role s1_extractor)",
                "classes": classes}
    out = {"classes": classes, "calls": defaultdict(int), "groups": 0, "merged": 0, "pending": 0, "refused": [],
           "dropped": 0, "merges": []}
    if not apply:
        n = {c: len([e for e in ents if e["class"] == c]) for c in classes}
        return {"classes": classes, "would_ask": {c: len(blocks([e for e in ents if e["class"] == c])) for c in classes},
                "names": n}
    log = Path(eng.cfg.home) / "agent-runs" / "consolidate-run-log.jsonl"
    model = (eng.cfg.llm_harness or {}).get("model") or eng.cfg.llm_model
    for cls in classes:
        for block in blocks(sorted((e for e in ents if e["class"] == cls), key=lambda e: e["label"].lower())):
            ids = {f"e{i + 1}": e for i, e in enumerate(block)}
            ans, how = _ask(eng, cls, block, ids, log)
            out["calls"][how] += 1
            if not ans:
                continue
            seen: set[str] = set()
            for g in ans:
                mem = [ids[i] for i in dict.fromkeys(g["ids"]) if i in ids and i not in seen]
                if len(mem) < 2 or len(mem) != len(set(g["ids"])):
                    out["dropped"] += 1        # unknown or repeated ids: the group is not trusted
                    continue
                seen.update(g["ids"])
                out["groups"] += 1
                top = _target(mem)
                for e in mem:
                    if e is top:
                        continue
                    if not eng.conn.execute("SELECT 1 FROM entity WHERE id=?", (e["id"],)).fetchone():
                        continue
                    note = f"agent {model} ({g['confidence']}): {g['reason']} (decision 109)"
                    pid = eng.propose("merge", {"new": e["id"], "near": top["id"], "similarity": None,
                                                "reason": "agent", "rule": "agent", "confidence": g["confidence"],
                                                "why": g["reason"][:400]}, None)
                    if g["confidence"] != "high":
                        out["pending"] += 1
                        continue
                    try:
                        review.accept(eng, pid, ACTOR, note)
                        out["merged"] += 1
                        out["merges"].append({"label": e["label"], "into": top["label"], "class": cls,
                                              "proposal": pid, "why": g["reason"]})
                    except review.ReviewError as ex:
                        review.reject(eng, pid, ACTOR, f"refused: {ex}")
                        out["refused"].append({"label": e["label"], "into": top["label"], "why": str(ex)})
    out["calls"] = dict(out["calls"])
    return out
