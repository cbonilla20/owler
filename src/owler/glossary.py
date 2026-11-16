"""Deterministic (S0) facts from a glossary in markdown (decision 90).

    ## Ledger                                  -> a term (an entity of the glossary's class) named "Ledger"
    The book of record of every posted entry.  -> Ledger definition "The book of record of every posted entry."
    Aliases: libro mayor (es), `ledger_v2`     -> Ledger alsoKnownAs "libro mayor" (lang es)
                                                  Ledger alsoKnownAs "ledger_v2" (an identifier in code)

Every heading below the document title is a term; its first paragraph (up to 600 characters) is the definition;
a line starting "Aliases:", "Also known as:", "AKA:" or "Synonyms:" lists other names, separated by commas or
semicolons. A trailing "(xx)" or "[xx]" with a two- or three-letter code gives the language; a name in backticks
is an identifier in code. Each fact quotes one verbatim paragraph or line of the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HEAD = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_ALIASES = re.compile(r"^[ \t]*[-*]?[ \t]*\**(?:aliases|also known as|aka|synonyms)\**[ \t]*:\**[ \t]*(.+)$", re.IGNORECASE)
_LANG = re.compile(r"^(.*?)\s*[(\[]([a-z]{2,3}(?:-[A-Za-z]{2})?)[)\]]$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
MAX_DEF = 600


@dataclass
class GlossaryFact:
    term: str
    predicate: str               # definition | alsoKnownAs
    value: str
    quote: str
    pos: int
    alias: dict | None = field(default=None)    # {raw, lang, code} for alsoKnownAs


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_]+", "", t)).strip().rstrip(":")


def parse_alias(item: str) -> dict | None:
    t = item.strip().strip(".")
    lang = None
    m = _LANG.match(t)
    if m:
        t, lang = m.group(1).strip(), m.group(2).lower()
    code = t.startswith("`") and t.endswith("`") and len(t) > 2
    t = t.strip("`").strip()
    return {"raw": t, "lang": lang, "code": code} if t else None


def facts(text: str) -> list[GlossaryFact]:
    out: list[GlossaryFact] = []
    lines, pos = [], 0
    for raw in text.splitlines(keepends=True):
        lines.append((pos, raw.rstrip("\r\n")))
        pos += len(raw)
    heads = [i for i, (_, ln) in enumerate(lines) if _HEAD.match(ln)]
    fenced, in_fence = set(), False
    for i, (_, ln) in enumerate(lines):
        if _FENCE.match(ln):
            in_fence = not in_fence
            fenced.add(i)
        elif in_fence:
            fenced.add(i)
    heads = [i for i in heads if i not in fenced]
    title_level = min((len(_HEAD.match(lines[i][1]).group(1)) for i in heads), default=1)
    for n, h in enumerate(heads):
        level = len(_HEAD.match(lines[h][1]).group(1))
        if level == title_level and sum(1 for i in heads if len(_HEAD.match(lines[i][1]).group(1)) == level) == 1:
            continue                                    # the one top heading is the document's title
        term = _clean(_HEAD.match(lines[h][1]).group(2))
        end = heads[n + 1] if n + 1 < len(heads) else len(lines)
        para: list[tuple[int, str]] = []
        done = False
        for i in range(h + 1, end):
            p, ln = lines[i]
            if i in fenced:
                if para:
                    done = True
                continue
            m = _ALIASES.match(ln)
            if m:
                if para:
                    done = True
                for item in re.split(r"[;,]", m.group(1)):
                    a = parse_alias(item)
                    if a and a["raw"].lower() != term.lower():
                        out.append(GlossaryFact(term, "alsoKnownAs", a["raw"], ln.strip(),
                                                p + len(ln) - len(ln.lstrip()), a))
                continue
            if not ln.strip():
                if para:
                    done = True
                continue
            if not done and not ln.lstrip().startswith(("|", ">", "!")):
                para.append((p, ln))
        if para:
            first_pos = para[0][0] + len(para[0][1]) - len(para[0][1].lstrip())
            quote = text[first_pos: para[-1][0] + len(para[-1][1])]
            if len(quote) > MAX_DEF:                     # a long paragraph: its first sentence
                m = re.match(r"(.{20,%d}?[.!?])(\s|$)" % MAX_DEF, quote, re.DOTALL)
                quote = m.group(1) if m else quote[:MAX_DEF]
            out.append(GlossaryFact(term, "definition", " ".join(quote.split()), quote, first_pos))
    return out
