"""Deterministic (S0) facts from a changelog in the Keep a Changelog layout (decision 56).

    ## [1.2.0] - 2024-03-01        -> Release:1.2.0 releasedOn 2024-03-01; follows the next release heading below it
    ### Fixed                      -> the change type of the entries under it
    - Crash on empty input (#45)   -> Release:1.2.0 change "Fixed: Crash on empty input (#45)"
                                      and, when the schema defines `mentions`, Release:1.2.0 mentions Issue:#45

A language model reading changelog lines invents issue or decision numbers for them; the headings and bullets have a
grammar, so a parser reads them exactly. Versions are keys (a leading `v` dropped); `[Unreleased]` is a release
called `Unreleased`. Each fact quotes one verbatim line of the file: the version heading, or the first line of the
entry (for `mentions`, the entry line that holds the reference).
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass

_HEAD = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_VERSION = re.compile(r"^\[?(?P<v>[vV]?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.\-+]+)?|[Uu]nreleased)\]?"
                      r"(?:.*?(?P<d>\d{4}-\d{2}-\d{2}))?")
_BULLET = re.compile(r"^([ \t]*)[-*+][ \t]+(\S.*)$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
MAX_CHANGE = 500


@dataclass
class ChangelogFact:
    release: str            # version key, e.g. "1.2.0" or "Unreleased"
    predicate: str          # releasedOn | follows | change | mentions
    value: str              # date, previous version, change text, or the referenced key
    quote: str              # one verbatim line of the file
    pos: int                # offset of the quote in the file
    cls: str | None = None  # for mentions: the class of the referenced key


def version_key(v: str) -> str:
    return "Unreleased" if v.lower() == "unreleased" else v.lstrip("vV")


def _lines(text: str):
    pos = 0
    for line in text.splitlines(keepends=True):
        yield pos, line.rstrip("\r\n")
        pos += len(line)


def facts(text: str, refs: dict[str, str] | None = None) -> list[ChangelogFact]:
    """Every fact the changelog states. `refs` maps a class name to its key regex: an entry that contains a match is
    linked to that entity with `mentions` (only when the schema defines the predicate)."""
    out: list[ChangelogFact] = []
    releases: list[tuple[str, str, int]] = []        # (key, heading line, pos) in file order: newest first
    release, kind, entry, fenced, prev_blank = None, None, None, False, False
    patterns = {c: re.compile(rf"(?<![\w#-])(?:{p})(?![\w-])", re.IGNORECASE) for c, p in (refs or {}).items()}

    def close():
        nonlocal entry
        if entry and release:
            first_pos, first_line, body = entry[0], entry[1], entry[2]
            joined = re.sub(r"\s+", " ", " ".join(body)).strip()
            if len(joined) > MAX_CHANGE:
                joined = joined[:MAX_CHANGE - 1].rstrip() + "…"
            out.append(ChangelogFact(release, "change", f"{kind}: {joined}" if kind else joined, first_line, first_pos))
            seen = set()
            for lpos, line in entry[3]:
                for cls, rx in patterns.items():
                    for m in rx.finditer(line):
                        if (cls, m.group(0).lower()) not in seen:
                            seen.add((cls, m.group(0).lower()))
                            out.append(ChangelogFact(release, "mentions", m.group(0), line.strip(), lpos + len(line) - len(line.lstrip()), cls))
        entry = None

    for pos, line in _lines(text):
        if _FENCE.match(line):
            fenced = not fenced
        if fenced:
            if entry:
                entry[3].append((pos, line))
            continue
        h = _HEAD.match(line)
        if h:
            close()
            title = h.group(2).strip()
            v = _VERSION.match(title) if len(h.group(1)) >= 2 else None
            if v:
                release, kind = version_key(v.group("v")), None
                releases.append((release, line.strip(), pos))
                if v.group("d"):
                    out.append(ChangelogFact(release, "releasedOn", v.group("d"), line.strip(), pos))
            elif release and len(h.group(1)) >= 2:
                kind = title.strip("[]* ")
            else:
                release, kind = None, None       # the file title or a section outside any release
            continue
        b = _BULLET.match(line)
        indent = len(b.group(1).expandtabs(4)) if b else None
        if b and (entry is None or indent <= entry[4]):
            close()
            if release:
                entry = [pos + len(line) - len(line.lstrip()), line.strip(), [b.group(2)], [(pos, line)], indent]
            prev_blank = False
            continue
        if entry is not None:
            if not line.strip():
                prev_blank = True
                continue
            if prev_blank and not b and not line[0].isspace():
                close()                          # a paragraph after the list
            else:
                entry[2].append(b.group(2) if b else line.strip())
                entry[3].append((pos, line))
        prev_blank = not line.strip()
    close()
    for (newer, line, pos), (older, _, _) in itertools.pairwise(releases):
        out.append(ChangelogFact(newer, "follows", older, line, pos))
    return out
