"""Deterministic (S0) facts from structured blocks inside prose: Mermaid flowcharts and folder trees (decision 49).

A language model reads a diagram's code badly: it takes node IDs (`g_port`) for names and turns a box that lists
items into pairwise dependencies. These blocks have a grammar, so a parser reads them exactly:

- flowchart arrow `A --> B` (also `-.->`, `==>`, labelled arrows, chains, `A & B --> C`)  -> A dependsOn B
- node inside `subgraph G["Label"] ... end`                                                -> node partOf G
- a box with no arrows whose label lists several items (`t3["a, b<br/>c"]`)                 -> each item partOf
  the enclosing subgraph (the box is a list, not a component)
- folder tree line `├── child` under `parent/`                                              -> child partOf parent
  (only in a block that is a tree: no box corners, most lines are branches; a drawn box-and-arrow diagram is left to
  the extractor as text)

Names are the labels, never the node IDs. Every fact quotes the block line it comes from, verbatim.
`hide()` blanks the blocks out of the text the extractor reads, keeping every other offset unchanged.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass

FENCE = re.compile(r"^(?P<fence>```|~~~)[ \t]*(?P<lang>[\w-]*)[^\n]*\n(?P<body>.*?)^(?P=fence)[ \t]*\r?$", re.MULTILINE | re.DOTALL)
_TREE = re.compile(r"[├└]──")
_TREE_LINE = re.compile(r"^[ \t│]*[├└]──")
# Box-drawing corners and junctions a folder tree never has: a block with them is a drawn diagram (boxes and arrows),
# whose `├──` are box edges, not tree branches.
_BOX = re.compile(r"[┌┐┘┬┴┼┤╭╮╯╰╔╗╚╝═║]")
_DRAWN = re.compile(r"[\u2500-\u257f\u2190-\u21ff\u25b2-\u25c4]")       # box lines, arrows, triangles


def is_tree(body: str) -> bool:
    """A folder tree: no box corners, and most lines are `├──` / `└──` branches (prose or a flow sketch with a few
    branch marks is not)."""
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if not lines or _BOX.search(body):
        return False
    return sum(bool(_TREE_LINE.match(ln)) for ln in lines) >= 0.6 * len(lines)
# An arrow, its style and its label: `-->`, `-.->`, `==>`, each with an optional `|label|`, or the inline forms
# `-- label -->`, `-. label .->`, `== label ==>`.
_ARROW = re.compile(r"""\s*(?:
      -\.\s*(?P<dl>"[^"]*"|[^.>|]*?)\s*\.->              # -. label .->
    | --\s+(?P<sl>"[^"]*"|[^->|][^>|]*?)\s+-->           # -- label -->
    | ==\s+(?P<tl>"[^"]*"|[^=>|][^>|]*?)\s+==>           # == label ==>
    | (?P<a>-->|==>|-\.->)(?:\|(?P<pl>[^|]*)\|)?        # --> / ==> / -.-> with optional |label|
    )\s*""", re.VERBOSE)
_STYLE = {"-->": "solid", "==>": "thick", "-.->": "dotted"}


def _arrow(m: re.Match) -> tuple[str, str | None]:
    """(style, label or None) of an arrow match."""
    if m.group("a"):
        style, label = _STYLE[m.group("a")], m.group("pl")
    else:
        style = "dotted" if m.group("dl") is not None else "thick" if m.group("tl") is not None else "solid"
        label = m.group("dl") if m.group("dl") is not None else m.group("tl") if m.group("tl") is not None else m.group("sl")
    label = (label or "").strip().strip('"').strip()
    return style, label or None
_NODE = re.compile(r"""^\s*([A-Za-z_][\w-]*)\s*(\[\[|\[\(|\[/|\[\\|\(\(|\(\[|\[|\(|\{\{|\{|>)(.*)$""")
_CLOSE = {"[[": "]]", "[(": ")]", "[/": "/]", "[\\": "\\]", "((": "))", "([": "])", "[": "]", "(": ")",
          "{{": "}}", "{": "}", ">": "]"}
_SKIP = re.compile(r"^\s*(?:%%|classDef|class\s|style\s|linkStyle|click\s|direction\s|flowchart|graph\s|graph$|end\s*$)")


@dataclass
class BlockFact:
    subject: str
    predicate: str          # dependsOn | partOf
    object: str
    quote: str              # the verbatim block line


def find_blocks(text: str) -> list[tuple[str, int, int]]:
    """(kind, start, end) of every fenced block Owler can parse: 'mermaid' flowcharts and folder 'tree's."""
    out = []
    for m in FENCE.finditer(text):
        body, lang = m.group("body"), m.group("lang").lower()
        if lang == "mermaid" and re.match(r"\s*(flowchart|graph)\b", body):
            out.append(("mermaid", m.start("body"), m.end("body")))
        elif lang in ("", "text", "txt", "tree", "plain") and is_tree(body):
            out.append(("tree", m.start("body"), m.end("body")))
    return out


def hide(text: str) -> str:
    """The text with parsed blocks replaced by spaces (same length, newlines kept): the extractor never sees them."""
    chars = list(text)
    for _, a, b in find_blocks(text):
        for i in range(a, b):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def facts(text: str, arrows=None) -> list[BlockFact]:
    """`arrows` (schema.ArrowsDef) says what each arrow states; None: every arrow is dependsOn."""
    out = []
    for kind, a, b in find_blocks(text):
        out += _mermaid(text[a:b], arrows) if kind == "mermaid" else _tree(text[a:b])
    return out


# ---- names -------------------------------------------------------------------------------------------------

def _unmark(s: str) -> str:
    """Drop markdown emphasis around a name (`x`, *x*, **x**, _x_) but keep underscores inside it (trade_quality)."""
    s = s.replace("`", "").strip().strip('"').strip("'").strip()
    return re.sub(r"^(\*\*|\*|__|_)(.+?)\1$", r"\2", s).strip()


_ITEM = re.compile(r"^[\w.\-/@]+(?: \([^)]*\))?$")       # one identifier, optionally with "(note)"


def _clean(label: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", label).split("\n")[0]
    s = _unmark(s).rstrip(",;").strip()
    s = re.sub(r"\s+", " ", s)
    m = re.match(r"^/\S*\s+(\S.*)$", s)          # route label "/agent AgentChatPage" -> "AgentChatPage"
    return (m.group(1) if m else s).strip(" -—:")


def _items(label: str) -> list[str]:
    """The items of a list box, or [] when the label is a name plus description lines."""
    items = [p for p in (_unmark(x) for x in re.split(r"<br\s*/?>|,", label)) if p]
    return items if len(items) > 1 and all(_ITEM.match(i) for i in items) else []


# ---- mermaid -------------------------------------------------------------------------------------------------

def _node(tok: str, labels: dict) -> str | None:
    """Parse `id`, `id["label"]`, `id[("label")]` ...; record the label; return the id."""
    tok = tok.strip()
    m = _NODE.match(tok)
    if not m:
        return tok if re.fullmatch(r"[A-Za-z_][\w-]*", tok) else None
    nid, opener, rest = m.groups()
    close = _CLOSE[opener]
    body = rest[: rest.rfind(close)] if close in rest else rest
    labels.setdefault(nid, body.strip().strip('"'))
    return nid


def _mermaid(body: str, arrows=None) -> list[BlockFact]:
    labels: dict[str, str] = {}
    edges: list[tuple[str, str, str, str, str | None]] = []     # (src, dst, line, style, label)
    member: dict[str, str] = {}             # node -> enclosing subgraph id
    stack: list[str] = []
    sub_labels: dict[str, str] = {}
    sub_lines: dict[str, str] = {}
    node_lines: dict[str, str] = {}
    for raw in body.splitlines():
        line = raw.strip()
        if not line or _SKIP.match(line):
            if re.match(r"^\s*end\s*$", line) and stack:
                stack.pop()
            continue
        m = re.match(r"^subgraph\s+([A-Za-z_][\w-]*)\s*(?:\[(.*)\])?\s*$", line)
        if m:
            sid, lab = m.group(1), (m.group(2) or m.group(1)).strip().strip('"')
            sub_labels[sid], sub_lines[sid] = lab, line
            if stack:
                member.setdefault(sid, stack[-1])
            stack.append(sid)
            continue
        found = list(_ARROW.finditer(line))
        if found:                                   # an edge line, maybe a chain with & groups
            cuts = [0] + [x for m in found for x in (m.start(), m.end())] + [len(line)]
            parts = [line[cuts[i]:cuts[i + 1]] for i in range(0, len(cuts), 2)]
            groups = [[n for n in (_node(t, labels) for t in p.split("&")) if n] for p in parts]
            for g in groups:
                for n in g:
                    if stack:
                        member.setdefault(n, stack[-1])
            for (src, dst), m in zip(itertools.pairwise(groups), found, strict=False):
                style, label = _arrow(m)
                edges += [(s, d, line, style, label) for s in src for d in dst]
            continue
        n = _node(line, labels)
        if n:
            node_lines.setdefault(n, line)
            if stack:
                member.setdefault(n, stack[-1])

    name = lambda i: _clean(sub_labels.get(i) or labels.get(i) or i)
    in_edge = {x for s, d, *_ in edges for x in (s, d)}
    out: list[BlockFact] = []
    for s, d, q, style, label in edges:
        if s == d or name(s) == name(d):
            continue
        rule = arrows.rule(label, style) if arrows is not None else None
        pred = rule.predicate if rule else "dependsOn"
        if pred == "none":
            continue
        a, b = (d, s) if rule and rule.reverse else (s, d)
        out.append(BlockFact(name(a), pred, name(b), q))
    for n, sid in member.items():
        lab = labels.get(n, "")
        items = _items(lab)
        if n not in in_edge and n not in sub_labels and len(items) > 1:   # a list box: its items belong to the group
            for it in items:
                out.append(BlockFact(_clean(it), "partOf", name(sid), node_lines.get(n, sub_lines[sid])))
        elif name(n) != name(sid):
            out.append(BlockFact(name(n), "partOf", name(sid), node_lines.get(n) or sub_lines.get(n) or sub_lines[sid]))
    seen, uniq = set(), []
    for f in out:
        k = (f.subject, f.predicate, f.object)
        if k not in seen and f.subject and f.object:
            seen.add(k)
            uniq.append(f)
    return uniq


# ---- folder trees ----------------------------------------------------------------------------------------------

def _tree(body: str) -> list[BlockFact]:
    out, stack = [], []                    # stack of (depth, name)
    for raw in body.splitlines():
        if not raw.strip():
            continue
        m = re.search(r"[├└]──\s*(.+)$", raw)
        if m:
            depth = (m.start() // 4) + 1
            entry = m.group(1)
        else:
            depth, entry = 0, raw.strip()
        entry = re.sub(r"\s+#.*$", "", entry).strip()
        nm = entry.rstrip("/").strip()
        if not nm or _DRAWN.search(nm):
            continue
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack:
            out.append(BlockFact(nm, "partOf", stack[-1][1], raw.rstrip()))
        stack.append((depth, nm))
    return out
