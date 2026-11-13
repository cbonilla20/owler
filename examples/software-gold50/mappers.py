"""S0 mappers for the software domain. Deterministic: no model calls."""

import re

from owler.models import Candidate, Record, Ref

CLOSING = re.compile(r"\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?)\s+#(\d+)", re.IGNORECASE)
# "does not fix #31", "won't close #4", "never fixed #7": a negation just before the verb cancels the link
_NEGATED = re.compile(r"(?:\b(?:not|never|no)|n't)\s+(?:\w+\s+)?$", re.IGNORECASE)


def closing_refs(text: str) -> list[str]:
    """Issue numbers a closing keyword links to, skipping negated mentions."""
    return sorted({m.group(1) for m in CLOSING.finditer(text) if not _NEGATED.search(text[max(0, m.start() - 30):m.start()])})


def _person(handle: str) -> Ref:
    return Ref("Person", key="@" + handle.lower().replace(" ", "-"))


def github_issues(rec: Record) -> list[Candidate]:
    d = rec.data
    is_pr = "pull_request" in d
    subj = Ref("PullRequest", key=f"PR#{d['number']}") if is_pr else Ref("Issue", key=f"#{d['number']}")
    q = rec.default_quote()
    when = (d.get("created_at") or "")[:10] or None
    state = "merged" if d.get("merged_at") else d["state"]
    out = [
        Candidate(subj, "title", d["title"], quote=f'"title": {rec.canon_json(d["title"])}', valid_from=when),
        Candidate(subj, "state", state, quote=q, valid_from=when),
        Candidate(subj, "authoredBy", _person(d["user"]), quote=f'"user": {rec.canon_json(d["user"])}', valid_from=when),
    ]
    if not is_pr:
        for lab in d.get("labels", []):
            out.append(Candidate(subj, "label", lab, quote=q, valid_from=when))
    else:
        for n in closing_refs(d.get("body") or ""):
            out.append(Candidate(subj, "fixes", Ref("Issue", key=f"#{n}"), quote=q, valid_from=when))
    return out


def git_log(rec: Record) -> list[Candidate]:
    sha, name, _email, date, subject, *rest = rec.text.strip().split("\x1f")
    body = rest[0] if rest else ""
    subj = Ref("Commit", key=sha.strip())
    when = date[:10]
    out = [
        Candidate(subj, "title", subject, quote=subject, valid_from=when),
        Candidate(subj, "authoredBy", _person(name), quote=name, valid_from=when),
    ]
    for n in closing_refs(subject + "\n" + body):
        out.append(Candidate(subj, "fixes", Ref("Issue", key=f"#{n}"), quote=(subject + "\n" + body).strip()[:300],
                             valid_from=when))
    return out


_HEAD = re.compile(r"^#\s+(ADR-\d+):\s*(.+)$", re.MULTILINE)
_STATUS = re.compile(r"^Status:\s*(\w+)", re.MULTILINE | re.IGNORECASE)


def adr_entity(uri: str, first_chunk: str):
    m = _HEAD.search(first_chunk)
    return Ref("Decision", key=m.group(1)) if m else None


def adr(rec: Record) -> list[Candidate]:
    out = []
    h = _HEAD.search(rec.text)
    if h:
        out.append(Candidate(Ref("Decision", key=h.group(1)), "title", h.group(2).strip(), quote=h.group(0).strip()))
    s = _STATUS.search(rec.text)
    if s:
        # the heading may be in another chunk: use the document entity from the source uri number
        key = None
        mk = re.search(r"adr-0*(\d+)", rec.source_uri, re.IGNORECASE)
        if mk:
            key = f"ADR-{int(mk.group(1))}"
        if key:
            out.append(Candidate(Ref("Decision", key=key), "status", s.group(1).lower(), quote=s.group(0).strip()))
    return out
