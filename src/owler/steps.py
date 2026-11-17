"""Deterministic (S0) facts from numbered procedures in markdown (decision 84).

    ## Process: Release a version      -> Process "Release a version"
    1. Freeze the main branch          -> Step "Release a version / 1. Freeze the main branch"
                                          stepOf the process, position "1"
    2. Run the smoke test              -> Step ".../ 2. Run the smoke test", position "2";
                                          step 1 precedes step 2 (quote: this line)

A language model reading a procedure keeps the facts and loses the order; the numbered list has a grammar, so a
parser reads it exactly. Only lists under a heading that names a process are read (by default "Process:",
"Procedure:", "Runbook:" or "Workflow:" followed by the name; a source can give its own heading regex with a
`name` group). Continuation lines and nested bullets belong to the step above them; the list ends at the next
heading of the same or a higher level. Each fact quotes one verbatim line of the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_HEADING = r"^(?:process|procedure|runbook|workflow)\s*[:\-\u2013\u2014]\s*(?P<name>.+)$"   # : - en/em dash
_HEAD = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_ITEM = re.compile(r"^[ \t]{0,3}(\d{1,3})[.)][ \t]+(\S.*)$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
MAX_LABEL = 160


@dataclass
class StepFact:
    subject: tuple[str, str]           # (class, label)
    predicate: str                     # stepOf | position | precedes
    object: tuple[str, str] | str      # (class, label) or a literal
    quote: str
    pos: int


def _clean(text: str) -> str:
    t = re.sub(r"[*_`]+", "", text)                 # markdown emphasis is not part of a name
    return re.sub(r"\s+", " ", t).strip().rstrip(".:")


def step_label(process: str, n: int, text: str) -> str:
    label = f"{process} / {n}. {_clean(text)}"
    return label if len(label) <= MAX_LABEL else label[:MAX_LABEL - 1].rstrip() + "…"


def facts(text: str, heading: str | None = None) -> list[StepFact]:
    rx = re.compile(heading or DEFAULT_HEADING, re.IGNORECASE)
    out: list[StepFact] = []
    process, level, fenced, prev = None, 0, False, None    # prev: (label, n) of the last step in this process
    pos = 0
    for raw in text.splitlines(keepends=True):
        line, here = raw.rstrip("\r\n"), pos
        pos += len(raw)
        if _FENCE.match(line):
            fenced = not fenced
        if fenced:
            continue
        h = _HEAD.match(line)
        if h:
            lvl, title = len(h.group(1)), _clean(h.group(2))
            if process and lvl > level:
                continue                                    # a sub-heading inside the procedure
            m = rx.match(title)
            process, level, prev = (_clean(m.group("name")), lvl, None) if m else (None, 0, None)
            continue
        if not process:
            continue
        it = _ITEM.match(line)
        if not it:
            continue
        n, body = int(it.group(1)), it.group(2)
        label, quote, qpos = step_label(process, n, body), line.strip(), here + len(line) - len(line.lstrip())
        out.append(StepFact(("Step", label), "stepOf", ("Process", process), quote, qpos))
        out.append(StepFact(("Step", label), "position", str(n), quote, qpos))
        if prev and n == prev[1] + 1:
            out.append(StepFact(("Step", prev[0]), "precedes", ("Step", label), quote, qpos))
        prev = (label, n)
    return out
