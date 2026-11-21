"""Do two names of one class name the same thing? Deterministic rules first, a categorizer question last (decision 106).

`judge(a, b, cls)` returns `(verdict, rule)`: verdict "same", "different" or None (the rules cannot tell). The rules
only read the two names; they are ordered so that a clear spelling variant wins before any "different" rule, and a
"different" rule wins before the looser "same" rules:

1. `spelling`     - the same words once case, separators, camelCase, plurals, accents and word order are ignored
                    (`arq Worker` / `arq Workers`, `ContentBlock` / `Content Blocks`, `Tier-A` / `A Tier`), unless
                    both are code of different shapes (`data_masker` module / `DataMasker` class) or paths that differ
                    (then `code`, different);
2. `numbers`      - both carry numbers and the numbers differ (`Criterion 1` / `Criterion 3`, `qwen3-vl-8b` / `Qwen2.5 VL 72B`);
3. `negation`     - a word of one is a negated word of the other (`Data Masking` / `Data Unmasking`);
4. `alias`        - one is the other's acronym, or the other's bracket is an abbreviation or expansion of its head
                    (`MMR` / `MMR (Maximal Marginal Relevance)`, `SLA` / `service level agreements (SLA)`). Two names with
                    one head and different brackets are different (`Report (CSV)` / `Report (PDF)`, rule
                    `qualifier`); any other bracket is a qualifier the rules cannot read, so the pair is asked;
5. `code`         - one or both names are code (a path, file, snake_case or CamelCase identifier) and they differ:
                    two identifiers name two things by construction, and code next to prose is the code *for* a thing
                    (`TextractEngine` / `Textract`, `utils.py` / `base.py`);
6. `generic_word` - equal once vendor or kind words are dropped (`Amazon Athena` / `athena`, `Billing Module` / `Billing`);
7. `narrower`     - one's words are a strict subset of the other's: the longer one is a kind or part of the shorter,
                    not the same thing (`Final Output` / `Output`, `conversation state` / `conversation`).
Anything else goes to the categorizer, with each name's own quotes as context (`question`).
"""

from __future__ import annotations

import re
import unicodedata

from .align import is_identifier, words

# Words that say what kind of thing or whose product it is, not which one ("Amazon Athena" is Athena).
GENERIC = {"module", "service", "system", "component", "tool", "library", "framework", "database", "db", "platform",
           "amazon", "aws", "google", "microsoft", "azure", "apache", "the"}
_NEG = ("un", "non", "de", "dis", "in", "anti")
_FILE = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
_CAMEL = re.compile(r"[a-z][A-Z][a-z]")
_CAMEL_ANY = re.compile(r"[a-z0-9][A-Z]|[A-Z]{2}[a-z]")      # DataMasker, S3Storage: for shape only
_DOTTED = re.compile(r"^\w+(\.\w+){2,}$")
_PAREN = re.compile(r"^(.*?)\s*\(([^()]+)\)\s*$")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _singular(w: str) -> str:
    if len(w) > 3 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _plain(name: str) -> str:
    """Accents off (`Configuración` -> `Configuracion`), so a spelling with and without them is one spelling."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch))


def toks(name: str) -> list[str]:
    return [_singular(w) for w in words(_plain(name))]


def key(name: str) -> str:
    """One spelling for every way of writing the same words: `Content Blocks`, `content_block`, `ContentBlock`."""
    return "".join(toks(name))


def is_code(name: str) -> bool:
    n = name.strip()
    return bool(is_identifier(n) or _FILE.search(n) or _DOTTED.match(n) or (" " not in n and _CAMEL.search(n)))


def _acronym(short: str, long: str) -> bool:
    s = short.strip()
    if " " in s or not (2 <= len(s) <= 6) or not s.isupper():
        return False
    w = words(long)
    return len(w) == len(s) and "".join(x[0] for x in w) == s.lower()


def _abbrev(short: str, head: str) -> bool:
    """`SLA` of `service level agreements`, `PR` of `pull requests`: an upper-case token whose letters occur in order in
    the head, the first at the start of one of its words (`DB` is not an abbreviation of `Tier 2`)."""
    s = short.strip()
    if " " in s or not (2 <= len(s) <= 6) or not s.isupper():
        return False
    low, h = s.lower(), " ".join(words(head))
    for start in (i for i, ch in enumerate(h) if ch == low[0] and (i == 0 or h[i - 1] == " ")):
        it = iter(h[start + 1:])
        if all(ch in it for ch in low[1:]):
            return True
    return False


def _shape(name: str) -> str:
    n = name.strip()
    if "/" in n or "\\" in n or _FILE.search(n) or _DOTTED.match(n):
        return "path"
    if "_" in n and " " not in n:
        return "snake"
    if " " not in n and _CAMEL_ANY.search(n):
        return "camel"
    return "prose"


def one_spelling(a: str, b: str) -> bool:
    """Same words in any case, separator, plural, accent or order, and not two code names of different shape: in
    code `data_masker` (a module) and `DataMasker` (its class) are two things, and two paths are equal or different."""
    ta, tb = toks(a), toks(b)
    if not ta or not (key(a) == key(b) or sorted(ta) == sorted(tb)):
        return False
    sa, sb = _shape(a), _shape(b)
    if "path" in (sa, sb):
        return _plain(a).strip().lower() == _plain(b).strip().lower()
    return {sa, sb} != {"snake", "camel"}


def _paren(a: str, b: str) -> str | None:
    """`same` when a bracket is another name of its head and the other name is one of the two, `different` for one
    head with two brackets, `ask` for any other bracket, None when neither name has one."""
    ma, mb = _PAREN.match(a), _PAREN.match(b)
    if ma and mb:
        return "different" if key(ma.group(1)) == key(mb.group(1)) else "ask"
    if not (ma or mb):
        return None
    m, other = (ma, b) if ma else (mb, a)
    head, inner = m.groups()
    names = _abbrev(inner, head) or _acronym(inner, head) or _acronym(head, inner)
    return "same" if names and key(other) in (key(head), key(inner)) else "ask"


def judge(a: str, b: str, cls: str = "") -> tuple[str | None, str | None]:
    ta, tb = toks(a), toks(b)
    if not ta or not tb:
        return None, None
    if one_spelling(a, b):
        return "same", "spelling"
    if key(a) == key(b) or sorted(ta) == sorted(tb):
        return "different", "code"
    na, nb = set(_NUM.findall(a)), set(_NUM.findall(b))
    if na and nb and na != nb:
        return "different", "numbers"
    oa, ob = set(ta) - set(tb), set(tb) - set(ta)
    if any(x == p + y for x in oa for y in ob for p in _NEG) or any(y == p + x for x in oa for y in ob for p in _NEG):
        return "different", "negation"
    p = _paren(a, b)
    if p == "same" or _acronym(a, b) or _acronym(b, a):
        return "same", "alias"
    if p == "different":
        return "different", "qualifier"
    if is_code(a) or is_code(b):
        return "different", "code"
    generic = GENERIC | set(toks(cls))
    ga, gb = [t for t in ta if t not in generic], [t for t in tb if t not in generic]
    if ga and gb and "".join(ga) == "".join(gb):
        return "same", "generic_word"
    if p == "ask":
        return None, None
    if set(ta) < set(tb) or set(tb) < set(ta):
        return "different", "narrower"
    return None, None


def question(a: str, b: str, cls: str, quotes_a: list[str], quotes_b: list[str]) -> tuple[str, dict]:
    """State and question for the categorizer: is this one thing written two ways? Each name brings its quotes."""
    def side(tag, name, qs):
        lines = "\n".join(f"- {q}" for q in qs[:3]) or "- (no quote)"
        return f"{tag}: \"{name}\" ({cls}). The documents say:\n{lines}"
    state = side("Name A", a, quotes_a) + "\n\n" + side("Name B", b, quotes_b)
    q = {"same": {"type": "noul", "instructions":
                  f"Are Name A and Name B two ways of writing the name of one and the same {cls or 'thing'}, "
                  "rather than two different things (a part, a kind, a version or a neighbour of each other)?"}}
    return state, q
