"""Agent question battery (decision 94): natural-language questions answered by an agent, scored offline.

`questions.yaml` in a domain lists {id, question, expect: [names], forbid: [names]}. An answers file is JSON
{id: {"answer": text, "tokens": n?, "seconds": s?}} (or {id: text}), written by `run` or by any agent by hand.
`score` checks each answer: correct when every `expect` name appears (case-insensitive, whole words) and no
`forbid` name does; recall is the share of `expect` names present; each double-quoted passage ("..." or “...”, at
least 12 characters, no backticks) is a citation, verified when it is verbatim (whitespace aside) in a stored source of the store.
`run` asks an agent through a command template, once per question, with or without the Owler MCP server, and
records its answer, tokens and seconds when the harness reports them.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
from pathlib import Path

import yaml

from .store import Store

# a citation is double-quoted text: no backticks inside (code spans are names, ids or files) and no space at its
# edges (that is the prose between two quotes paired the wrong way)
_QUOTES = re.compile(r"\"([^\"\n`]{12,})\"|“([^”\n`]{12,})”")


def load(path: Path) -> list[dict]:
    qs = yaml.safe_load(Path(path).read_text()) or []
    for q in qs:
        if not q.get("id") or not q.get("question") or not q.get("expect"):
            raise ValueError(f"{path}: each question needs id, question and expect")
    return qs


def _has(text: str, name: str) -> bool:
    return re.search(r"(?<![\w#@/-])" + re.escape(name.lower()) + r"(?![\w/-])", text.lower()) is not None


def _sources_text(st: Store) -> str:
    from .evidence import read_verified
    out = []
    for r in st.conn.execute("SELECT DISTINCT sha256 FROM source").fetchall():
        t = read_verified(st.cfg, r["sha256"])
        if t:
            out.append(" ".join(t.split()))
    for r in st.conn.execute("SELECT text FROM chunk").fetchall():   # tabular rows are quoted as canonical JSON
        out.append(" ".join(r["text"].split()))
    return "\n".join(out)


def score(qs: list[dict], answers: dict, st: Store | None = None) -> dict:
    corpus = _sources_text(st) if st is not None else None
    rows, tokens, secs, cost = [], 0, 0.0, 0.0
    for q in qs:
        a = answers.get(q["id"])
        if isinstance(a, str):
            a = {"answer": a}
        text = (a or {}).get("answer") or ""
        hit = [n for n in q["expect"] if _has(text, n)]
        bad = [n for n in q.get("forbid") or [] if _has(text, n)]
        quotes = [q for q in (next(g for g in m.groups() if g) for m in _QUOTES.finditer(text))
                  if q == q.strip() and q[:1] not in ".,;:)"]
        ok_q = [x for x in quotes if corpus is not None and " ".join(x.split()) in corpus]
        rows.append({"id": q["id"], "answered": bool(text), "correct": bool(text) and len(hit) == len(q["expect"])
                     and not bad, "recall": round(len(hit) / len(q["expect"]), 3),
                     "missing": [n for n in q["expect"] if n not in hit], "forbidden": bad,
                     "citations": len(quotes), "citations_verified": len(ok_q) if corpus is not None else None,
                     "tokens": (a or {}).get("tokens"), "seconds": (a or {}).get("seconds")})
        tokens += (a or {}).get("tokens") or 0
        cost += (a or {}).get("cost_usd") or 0
        secs += (a or {}).get("seconds") or 0
    n = len(rows) or 1
    cit = sum(r["citations"] for r in rows)
    ver = sum(r["citations_verified"] or 0 for r in rows)
    return {"questions": len(rows), "answered": sum(r["answered"] for r in rows),
            "correct": sum(r["correct"] for r in rows), "accuracy": round(sum(r["correct"] for r in rows) / n, 3),
            "mean_recall": round(sum(r["recall"] for r in rows) / n, 3), "citations": cit,
            "citations_verified": ver if corpus is not None else None,
            "citation_precision": round(ver / cit, 3) if cit and corpus is not None else None,
            "tokens": tokens or None, "cost_usd": round(cost, 4) or None, "seconds": round(secs, 1) or None,
            "results": rows}


PROMPT_WITH = ("Answer the question using the owler MCP tools (search, entity, path, evidence). Name every entity by "
               "its key or name, and quote, in double quotes, the verbatim source passage behind each fact.\n\n")
PROMPT_WITHOUT = ("Answer the question by reading the files in {data}. Name every entity by its key or name, and "
                  "quote, in double quotes, the verbatim source passage behind each fact.\n\n")


def run(qs: list[dict], cmd: str, with_owler: bool, data_dir: Path, out: Path, timeout: int = 600) -> dict:
    """Ask each question with `cmd` (a shell-free template: {prompt} is replaced by the question prompt, passed
    as one argument). If the command prints JSON with `result` and `usage` (Claude Code `--output-format json`),
    the answer and tokens are taken from it; else stdout is the answer. Answers are saved as they come."""
    answers = json.loads(out.read_text()) if out.exists() else {}
    for q in qs:
        if q["id"] in answers:
            continue
        prompt = (PROMPT_WITH if with_owler else PROMPT_WITHOUT.format(data=data_dir)) + q["question"]
        argv = [prompt if a == "{prompt}" else a for a in shlex.split(cmd)]
        t0 = time.time()
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        entry = {"answer": p.stdout.strip(), "seconds": round(time.time() - t0, 1)}
        try:
            j = json.loads(p.stdout)
            u = j.get("usage") or {}
            entry = {**entry, "answer": j.get("result") or "",
                     "tokens": sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens",
                                                           "cache_creation_input_tokens", "cache_read_input_tokens")),
                     **({"cost_usd": j["total_cost_usd"]} if j.get("total_cost_usd") is not None else {}),
                     **({"turns": j["num_turns"]} if j.get("num_turns") is not None else {})}
        except (ValueError, AttributeError):
            pass
        if p.returncode:
            entry["error"] = p.stderr.strip()[-400:]
        answers[q["id"]] = entry
        out.write_text(json.dumps(answers, indent=1, ensure_ascii=False))
    return answers
