"""Domain schema (schema.yaml): single source of truth, compiled to SHACL."""

from __future__ import annotations

import re
import typing
import unicodedata
from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, RDFS, SH

from .tables import RowMap
from .tables import check as check_map

O = Namespace("https://owler.dev/o/")
ANY = "Thing"                           # the class every class is (decision 101); not definable

# Standard vocabularies a schema may map to with `same_as` (projection only; the store keeps its own terms).
VOCAB = {"prov": Namespace("http://www.w3.org/ns/prov#"), "dcterms": Namespace("http://purl.org/dc/terms/"),
         "schema": Namespace("https://schema.org/")}


def vocab_iri(curie: str) -> URIRef:
    prefix, _, local = curie.partition(":")
    if prefix not in VOCAB or not local:
        raise ValueError(f"same_as {curie!r}: use one of {sorted(VOCAB)} as prefix, e.g. dcterms:title")
    return VOCAB[prefix][local]
ENT = "urn:owler:e:"


def ent_iri(entity_id: str) -> URIRef:
    return URIRef(ENT + entity_id)


Visibility = typing.Literal["public", "customer", "internal"]   # who may see an element (decision 86)

# Literal ranges (decision 105): a value is stored as text and checked against its type's pattern, at the gate and in
# SHACL. `date` keeps its prefix check (a date-time passes); the others match the whole value.
LITERAL_PATTERNS = {
    "string": None,
    "date": r"^\d{4}-\d{2}-\d{2}",
    "integer": r"^[+-]?\d+$",
    "float": r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$",
    "boolean": r"^(true|false)$",
    "datetime": r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$",
}
LITERALS = tuple(LITERAL_PATTERNS)


def literal_error(rng: str, value: str) -> str | None:
    """Why `value` is not a valid `rng` literal, or None."""
    pat = LITERAL_PATTERNS.get(rng)
    if pat is None or re.match(pat, value):
        return None
    return f"{value!r} is not an ISO date" if rng == "date" else f"{value!r} is not {_a(rng)}"


def _a(word: str) -> str:
    return ("an " if word[0] in "aeiou" else "a ") + word


class AliasDef(BaseModel):
    """Another name for a class or predicate (decision 105), with the language or a code flag, as on glossary
    aliases (decision 90): `{text: grupo, lang: es}` or `{text: order_items, code: true}`."""
    text: str
    lang: str | None = None
    code: bool = False


def alias_texts(aliases: list) -> list[str]:
    return [a if isinstance(a, str) else a.text for a in aliases]


class MergeDef(BaseModel):
    """How unkeyed names of a class are joined by embedding similarity (decision 55). Exact keys and normalised
    aliases always join; this only governs the embedding step."""
    embedding: bool = True              # false: never join or propose by embedding (only key / alias)
    propose: float | None = None        # similarity for a merge proposal; None = the config value
    auto: float | None = None           # similarity for an automatic join; None = the config value
    # true: `consolidate --apply` asks the profile's agent engine which names of this class are one thing (people
    # under a full name and a handle, `Lucia Vega` / `lvega-acme`), decision 109
    agent: bool = False


class ClassDef(BaseModel):
    description: str = ""
    aliases: list[str | AliasDef] = Field(default_factory=list)   # other names, shown to S1 (decision 105)
    parent: str | None = None
    key_pattern: str | None = None      # regex for S0/S1 keys, e.g. "ADR-\\d+"
    key_case: str = "upper"             # upper | lower | keep
    # strict: machine IDs (#12, ADR-7, SHAs); a key that fails key_pattern is quarantined as bad_key:<Class>.
    # loose: human handles; the key is NFC-normalised (and case-folded per key_case) before the pattern check.
    key_policy: typing.Literal["strict", "loose"] = "strict"   # rdflib.Literal shadows the bare name
    required: list[str] = Field(default_factory=list)
    triage: dict | None = None          # {predicate, question, options{name: description}}
    same_as: list[str] = Field(default_factory=list)   # standard classes for the SPARQL view, e.g. prov:Agent
    merge: MergeDef = Field(default_factory=MergeDef)
    # true: every entity of this class must have an entry in a glossary source; `check-graph` lists those without
    # one as `no_glossary_entry` (decision 90)
    glossary: bool = False
    visibility: Visibility | None = None   # None: the schema's default_visibility (decision 86)
    profiles: list[str] = Field(default_factory=list)   # audience profiles that may see it; empty: every profile


class Cardinality(BaseModel):
    """How many values each end of a predicate may have (decision 83). `objects: one`: a subject has at most one
    object (the same as `functional: true`); `subjects: one`: an object has at most one subject."""
    objects: typing.Literal["one", "many"] = "many"
    subjects: typing.Literal["one", "many"] = "many"


class PredicateDef(BaseModel):
    description: str = ""
    aliases: list[str | AliasDef] = Field(default_factory=list)   # other names for the verb (decision 105)
    domain: list[str] | str
    range: list[str] | str              # class names, or a literal type: string | date | integer | float | boolean | datetime
    enum: list[str] | None = None
    functional: bool = False
    s1: bool = False                    # may S1 propose this predicate from prose?
    verb: str | None = None             # sentence template for yes/no checks: "{s} supersedes {o}"
    same_as: str | list[str] | None = None   # standard properties for the SPARQL view, e.g. dcterms:title
    support_min: float | None = None    # S1 only: this predicate's own support threshold (None: the engine's)
    shape: typing.Literal["definition"] | None = None   # S1 facts must have this shape (decision 71)
    # Verb metadata (decision 83): the name of the reverse reading ("partOf" -> "hasPart"), how many values each
    # end may have, and why the verb is in the schema.
    inverse: str | None = None
    cardinality: Cardinality | None = None
    reason: str | None = None
    visibility: Visibility | None = None   # decision 86
    profiles: list[str] = Field(default_factory=list)
    replace: bool = False               # redefining an inherited predicate: drop its domain and range (decision 100)

    def one_object(self) -> bool:
        """At most one object per subject: `functional: true` or `cardinality.objects: one`."""
        return self.functional or (self.cardinality is not None and self.cardinality.objects == "one")

    def one_subject(self) -> bool:
        """At most one subject per object (`cardinality.subjects: one`). On a literal range it makes the value
        unique: no two subjects share it (decision 105)."""
        return self.cardinality is not None and self.cardinality.subjects == "one"

    def sentence(self, name: str, s: str, o: str) -> str:
        """The claim the support check asks about: the `verb` template, else a readable default (decision 64).
        Never "X partOf Y" or "X definition Z": the categorizer answers yes to ungrammatical claims far too often."""
        if self.verb:
            return self.verb.format(s=s, o=o)
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").lower()
        if all(r in LITERALS for r in self.ranges()):
            return f'the {words} of {s} is "{o}"'
        return f"{s} {words} {o}"

    def domains(self) -> list[str]:
        return [self.domain] if isinstance(self.domain, str) else list(self.domain)

    def ranges(self) -> list[str]:
        return [self.range] if isinstance(self.range, str) else list(self.range)

    def same_as_list(self) -> list[str]:
        return [self.same_as] if isinstance(self.same_as, str) else list(self.same_as or [])


class ArrowRule(BaseModel):
    predicate: str                      # a predicate with Component in domain and range, or "none" (skip the arrow)
    reverse: bool = False               # true: `A --> B` states `B <predicate> A` (e.g. "contains" -> partOf)


class ArrowsDef(BaseModel):
    """What a Mermaid arrow states (decision 57). First match wins: the arrow's label (case-insensitive, exact), then
    its style (solid `-->`, dotted `-.->`, thick `==>`), then `default`."""
    default: str | ArrowRule = "dependsOn"
    styles: dict[typing.Literal["solid", "dotted", "thick"], str | ArrowRule] = Field(default_factory=dict)
    labels: dict[str, str | ArrowRule] = Field(default_factory=dict)

    @staticmethod
    def _rule(r: str | ArrowRule) -> ArrowRule:
        return r if isinstance(r, ArrowRule) else ArrowRule(predicate=r)

    def rule(self, label: str | None, style: str) -> ArrowRule:
        if label:
            key = " ".join(label.lower().split())
            for k, v in self.labels.items():
                if " ".join(k.lower().split()) == key:
                    return self._rule(v)
        return self._rule(self.styles.get(style, self.default))

    def rules(self) -> list[ArrowRule]:
        return [self._rule(r) for r in (self.default, *self.styles.values(), *self.labels.values())]


class GlossaryDef(BaseModel):
    """Which class a glossary's terms are (decision 90)."""
    cls: str = Field("Concept", alias="class")


class StepsDef(BaseModel):
    """Which headings introduce a numbered procedure (decision 84): a regex with a `name` group, matched
    case-insensitively against the heading text. Default: "Process:", "Procedure:", "Runbook:", "Workflow:"."""
    heading: str | None = None


class BlocksDef(BaseModel):
    arrows: ArrowsDef = Field(default_factory=ArrowsDef)


FORMATS = ("json", "csv", "sql", "yaml", "markdown", "text", "gitlog", "code",   # code: a repo at a commit (decision 89)
           "pdf", "xlsx", "docx", "pptx", "html", "email", "subtitles", "image", "audio")   # rendered files (decision 111)
TABULAR = ("json", "csv", "sql", "yaml", "xlsx")   # one row per chunk; the row is the chunk's canonical JSON
PROSE = ("markdown", "text", "docx", "pptx", "html", "email")   # line parsers (changelog, steps, glossary) read these
MARKDOWNISH = ("markdown", "docx", "pptx", "html", "email")     # chunked by heading; `sections` works on them


class SourceDef(BaseModel):
    format: str                         # one of FORMATS; files of the rendered formats are converted first (decision 111)
    # Rendered files (decision 111). `ocr`: read PDF pages without a text layer (and `image` sources) with Tesseract;
    # true or {lang: eng, dpi: 300, psm: 3}. `sheets`: which sheets of an xlsx (default all); `header_row`: the row
    # holding the column names (default 1).
    ocr: bool | dict | None = None
    sheets: list[str] | None = None
    header_row: int = 1
    mapper: str | None = None           # function name in mappers.py
    # Tabular sources: rows to facts with no Python (decision 80, tables.py). Runs after `mapper` if both are set.
    map: list[RowMap] | None = None
    # format: sql: the read-only query `owler ingest-db` runs on a connection (decision 81, connections.py)
    query: str | None = None
    # S1 on this source: false, true (every predicate with s1: true) or a list of predicates. A list keeps the
    # extractor's prompt small: only those predicates and the classes they use (decision 46).
    # A list of lists runs one S1 pass per inner list, each with its own small prompt (decision 97): a predicate
    # whose wording fights the others (a rejection that is factual) gets a pass of its own.
    s1: bool | list[str] | list[list[str]] = False
    # Parse Mermaid flowcharts and folder trees deterministically (S0) and hide them from S1 (decision 49).
    # Needs Component, partOf and dependsOn (extends: [core]).
    # `true` or {arrows: ...} to say what each arrow means (decision 57; default: every arrow is dependsOn).
    blocks: bool | BlocksDef = False
    # Parse the source as a changelog (Keep a Changelog headings and bullets) into Release facts (decision 56).
    # Needs Release, releasedOn, follows and change (extends: [changelog]).
    changelog: bool = False
    # Read numbered lists under a "Process: <name>" heading as ordered Step facts (decision 84, steps.py).
    # Needs Process, Step, stepOf, position and precedes (extends: [operations]).
    steps: bool | StepsDef = False
    # Read the source as a glossary: headings are terms, their first paragraph the definition, an "Aliases:" line
    # other names with language or code flags (decision 90, glossary.py). Needs definition and alsoKnownAs.
    glossary: bool | GlossaryDef = False
    # Hand-authored, reviewed entries (decision 91): its facts have origin `authored`; an extracted fact that
    # contradicts one (a second value of a one-value predicate) goes to review instead of the store.
    authored: bool = False
    # Read the source as an Apache Ossie semantic model: datasets, fields, metrics and joins as facts quoting the
    # model's own lines (decision 95). Needs the shipped pack semantic_layer.
    ossie: bool = False
    # Markdown: give S1 and the support check the headings each chunk sits under ("Workflows > Review and apply"),
    # as context only (decision 102). A stage written up in its own section can then be tied to its process.
    sections: bool = False
    doc_entity: str | None = None       # function name returning the document's entity

    def s1_passes(self) -> list[list[str] | None]:
        """The S1 passes over each chunk: [None] for every s1 predicate, [list] for one prompt, or one per list."""
        if not self.s1:
            return []
        if self.s1 is True:
            return [None]
        if all(isinstance(x, list) for x in self.s1):
            return [list(x) for x in self.s1]
        return [list(self.s1)]
    # Who may read what this source says (decision 86): a fact is shown to an audience only with evidence from a
    # source it may see, so an internal document never leaks through a quote.
    visibility: Visibility | None = None
    profiles: list[str] = Field(default_factory=list)


class Schema(BaseModel):
    version: str
    # What the schema is (decision 105): a stable id (lowercase, `-` or `_`) and a readable name. Optional.
    id: str | None = None
    name: str | None = None
    extends: list[str] = Field(default_factory=list)   # "core" (shipped with Owler) or paths to other schema files
    classes: dict[str, ClassDef] = Field(default_factory=dict)
    predicates: dict[str, PredicateDef] = Field(default_factory=dict)
    sources: dict[str, SourceDef] = Field(default_factory=dict)
    # Which source kind a file is, by glob on its path relative to the folder ingested (decision 111): first match
    # wins. `owler ingest DIR` without --kind uses it, then the one source kind whose format the file's bytes show.
    route: dict[str, str] = Field(default_factory=dict)
    # Visibility of every class, predicate and source that does not set its own (decision 86). `internal` by
    # default: an element is shown to a customer-facing view only when the schema says so.
    default_visibility: Visibility = "internal"

    def is_literal_range(self, pred: str) -> bool:
        return all(r in LITERALS for r in self.predicates[pred].ranges())

    def ancestors(self, cls: str) -> list[str]:
        """The class, its parents, and `Thing`: a domain or range of Thing accepts any class (decision 101)."""
        out, cur = [], cls
        while cur and cur != ANY:
            out.append(cur)
            cur = self.classes[cur].parent
        return out + [ANY]

    def validate_self(self) -> list[str]:
        errs = []
        for p, d in self.predicates.items():
            if d.shape == "definition" and d.ranges() != ["string"]:
                errs.append(f"predicate {p}: shape definition needs range string")
            if d.support_min is not None and not 0 < d.support_min <= 1:
                errs.append(f"predicate {p}: support_min must be in (0, 1]")
            if d.functional and d.cardinality and d.cardinality.objects == "many":
                errs.append(f"predicate {p}: functional: true contradicts cardinality.objects: many")
            lits = [r for r in d.ranges() if r in LITERALS]
            if lits and len(lits) != len(d.ranges()):
                errs.append(f"predicate {p}: a range mixes literal types and classes")
            for v in d.enum or []:
                bad = [r for r in lits if literal_error(r, v)]
                if lits and len(bad) == len(lits):
                    errs.append(f"predicate {p}: enum value {v!r} is not {_a(lits[0])}")
            if d.inverse is not None:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", d.inverse):
                    errs.append(f"predicate {p}: inverse {d.inverse!r} must be a name like hasPart")
                elif d.inverse in self.predicates and d.inverse != p:
                    errs.append(f"predicate {p}: inverse {d.inverse!r} is already a predicate")
                elif all(r in LITERALS for r in d.ranges()):
                    errs.append(f"predicate {p}: inverse needs an entity range")
        for c, d in self.classes.items():
            if d.parent and d.parent not in self.classes:
                errs.append(f"class {c}: unknown parent {d.parent}")
            for r in d.required:
                if r not in self.predicates:
                    errs.append(f"class {c}: required predicate {r} undefined")
            m = d.merge
            for name, v in (("propose", m.propose), ("auto", m.auto)):
                if v is not None and not 0 < v <= 1:
                    errs.append(f"class {c}: merge.{name} must be in (0, 1]")
            if m.propose is not None and m.auto is not None and m.auto < m.propose:
                errs.append(f"class {c}: merge.auto is below merge.propose")
            for v in d.same_as:
                try:
                    vocab_iri(v)
                except ValueError as e:
                    errs.append(f"class {c}: {e}")
        for pat, k in self.route.items():
            if k not in self.sources:
                errs.append(f"route {pat!r}: source kind {k!r} undefined")
        for k, s in self.sources.items():
            if s.format not in FORMATS:
                errs.append(f"source {k}: format {s.format!r} is not one of {list(FORMATS)}")
            if s.format == "sql" and not (s.query or "").strip():
                errs.append(f"source {k}: format sql needs a query")
            if s.query and s.format != "sql":
                errs.append(f"source {k}: query needs format sql")
            if s.map is not None:
                if s.format not in TABULAR:
                    errs.append(f"source {k}: map needs a tabular format ({', '.join(TABULAR)})")
                errs += check_map(s.map, self, k)
            if s.blocks and not ({"partOf", "dependsOn"} <= set(self.predicates) and "Component" in self.classes):
                errs.append(f"source {k}: blocks: true needs Component, partOf and dependsOn (add extends: [core])")
            if isinstance(s.blocks, BlocksDef):
                for r in s.blocks.arrows.rules():
                    d = self.predicates.get(r.predicate)
                    if r.predicate == "none":
                        continue
                    if d is None:
                        errs.append(f"source {k}: arrow predicate {r.predicate} undefined")
                    elif "Component" not in d.domains() or "Component" not in d.ranges():
                        errs.append(f"source {k}: arrow predicate {r.predicate} must link Component to Component")
            if s.changelog and not ({"releasedOn", "follows", "change"} <= set(self.predicates)
                                    and "Release" in self.classes):
                errs.append(f"source {k}: changelog: true needs Release, releasedOn, follows and change "
                            "(add extends: [changelog])")
            if s.changelog and s.format not in PROSE:
                errs.append(f"source {k}: changelog: true needs a prose format ({', '.join(PROSE)})")
            if s.changelog and "mentions" in self.predicates and "Release" not in self.predicates["mentions"].domains():
                errs.append(f"source {k}: predicate mentions must have Release in its domain")
            if s.sections and s.format not in MARKDOWNISH:
                errs.append(f"source {k}: sections: true needs a markdown format ({', '.join(MARKDOWNISH)})")
            if s.steps:
                if not ({"stepOf", "position", "precedes"} <= set(self.predicates)
                        and {"Process", "Step"} <= set(self.classes)):
                    errs.append(f"source {k}: steps: true needs Process, Step, stepOf, position and precedes "
                                "(add extends: [operations])")
                if s.format not in PROSE:
                    errs.append(f"source {k}: steps: true needs a prose format ({', '.join(PROSE)})")
                if isinstance(s.steps, StepsDef) and s.steps.heading:
                    try:
                        if "name" not in re.compile(s.steps.heading).groupindex:
                            errs.append(f"source {k}: steps.heading needs a (?P<name>...) group")
                    except re.error as e:
                        errs.append(f"source {k}: steps.heading is not a regex: {e}")
            if s.glossary:
                gc = s.glossary.cls if isinstance(s.glossary, GlossaryDef) else "Concept"
                if gc not in self.classes:
                    errs.append(f"source {k}: glossary class {gc} undefined")
                for p in ("definition", "alsoKnownAs"):
                    if p not in self.predicates:
                        errs.append(f"source {k}: glossary: true needs {p} (add extends: [glossary])")
                    elif gc in self.classes and not any(a in self.predicates[p].domains() for a in self.ancestors(gc)):
                        errs.append(f"source {k}: predicate {p} does not apply to glossary class {gc}")
                if s.format not in PROSE:
                    errs.append(f"source {k}: glossary: true needs a prose format ({', '.join(PROSE)})")
            if s.ocr and s.format not in ("pdf", "image"):
                errs.append(f"source {k}: ocr needs format pdf or image")
            if (s.sheets or s.header_row != 1) and s.format != "xlsx":
                errs.append(f"source {k}: sheets and header_row need format xlsx")
            if s.header_row < 1:
                errs.append(f"source {k}: header_row starts at 1")
            if s.format == "email" and not ({"sentBy", "sentTo", "copiedTo", "sentOn", "subject", "inReplyTo",
                                              "attachment", "displayName"} <= set(self.predicates)
                                             and {"Message", "Correspondent"} <= set(self.classes)):
                errs.append(f"source {k}: format email needs the email pack (add extends: [email])")
            if s.ossie:
                need = {"readsFrom", "fieldOf", "metricOf", "usesDataset", "joinsTo", "expression", "summary"}
                if not (need <= set(self.predicates) and {"Dataset", "DataField", "Metric"} <= set(self.classes)):
                    errs.append(f"source {k}: ossie: true needs the semantic_layer pack (add extends: [semantic_layer])")
                if s.format != "text":
                    errs.append(f"source {k}: ossie: true needs format text (the model file is read as written)")
            if isinstance(s.s1, list):
                if any(isinstance(x, list) for x in s.s1) and not all(isinstance(x, list) for x in s.s1):
                    errs.append(f"source {k}: s1 is a list of predicates or a list of passes, not both")
                for p in [q for ps in s.s1_passes() for q in (ps or [])]:
                    if p not in self.predicates:
                        errs.append(f"source {k}: s1 predicate {p} undefined")
                    elif not self.predicates[p].s1:
                        errs.append(f"source {k}: predicate {p} has s1: false and cannot be extracted")
        if ANY in self.classes:
            errs.append(f"class {ANY}: the name is reserved (a domain or range of {ANY} means any class)")
        for p, d in self.predicates.items():
            for c in d.domains():
                if c not in self.classes and c != ANY:
                    errs.append(f"predicate {p}: unknown domain {c}")
            for r in d.ranges():
                if r not in self.classes and r not in LITERALS and r != ANY:
                    errs.append(f"predicate {p}: unknown range {r}")
            for v in d.same_as_list():
                try:
                    vocab_iri(v)
                except ValueError as e:
                    errs.append(f"predicate {p}: {e}")
        errs += self._check_names()
        return errs

    def _check_names(self) -> list[str]:
        """The schema id, and aliases (decision 105): an alias is not empty and does not name another element."""
        errs = []
        if self.id is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", self.id):
            errs.append(f"schema id {self.id!r}: use lowercase letters, digits, - or _")
        names = {n.lower(): f"class {n}" for n in self.classes} | {n.lower(): f"predicate {n}" for n in self.predicates}
        for kind, items in (("class", self.classes), ("predicate", self.predicates)):
            for n, d in items.items():
                for a in alias_texts(d.aliases):
                    if not a.strip():
                        errs.append(f"{kind} {n}: empty alias")
                    elif a.strip().lower() in names and names[a.strip().lower()] != f"{kind} {n}":
                        errs.append(f"{kind} {n}: alias {a!r} is the name of {names[a.strip().lower()]}")
        return errs

    def _prep(self, cls: str, text: str) -> str:
        return unicodedata.normalize("NFC", text) if self.classes[cls].key_policy == "loose" else text

    def check_key(self, cls: str, key: str) -> str | None:
        """The key to store for an S0/S1 key of `cls`, or None if it does not match key_pattern.
        Strict classes keep the key as given; loose classes get NFC and key_case applied."""
        d = self.classes[cls]
        if not d.key_pattern:
            return key
        k = self._prep(cls, key.strip())
        if not re.fullmatch(d.key_pattern, k, flags=re.IGNORECASE):
            return None
        if d.key_policy == "loose":
            k = k.lower() if d.key_case == "lower" else k.upper() if d.key_case == "upper" else k
        return k

    def extract_key(self, cls: str, text: str) -> str | None:
        """Find a key of `cls` anywhere in `text` (e.g. 'ADR-3: Use PostgreSQL' -> 'ADR-3')."""
        pat = self.classes[cls].key_pattern
        if not pat:
            return None
        text = self._prep(cls, text)
        m = re.search(r"(?<![\w])(?:" + pat + r")(?![\w])", text, flags=re.IGNORECASE)
        return self.normalize_key(cls, m.group()) if m else None

    def normalize_key(self, cls: str, text: str) -> str | None:
        """Return the canonical key if `text` is exactly a key of `cls` (digits normalised)."""
        pat = self.classes[cls].key_pattern
        if not pat:
            return None
        text = self._prep(cls, text)
        m = re.fullmatch(pat, text.strip(), flags=re.IGNORECASE)
        if not m:
            return None
        t = text.strip()
        t = t.upper() if self.classes[cls].key_case == "upper" else t.lower() if self.classes[cls].key_case == "lower" else t
        return re.sub(r"\d+", lambda d: str(int(d.group())), t)


CORE_DIR = Path(__file__).parent / "schemas"
JSON_SCHEMA = CORE_DIR / "schema.json"


def json_schema() -> dict:
    """The JSON Schema of schema.yaml (decision 105), from the models above; shipped as `schemas/schema.json` so an
    editor can check a schema file (`# yaml-language-server: $schema=<path or URL>`). Load-time rules that need the
    whole schema (unknown classes, alias clashes) stay in `validate_self`."""
    js = Schema.model_json_schema()
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://owler.dev/schema/schema.json", **js,
            "title": "Owler schema.yaml",
            "description": "Classes, predicates and sources of an Owler domain."}


def _as_list(x) -> list:
    return [x] if isinstance(x, str) else list(x or [])


def _fold_predicate(mine: dict, base: dict) -> dict:
    """A predicate the extending file redefines (decision 100). Its own fields win, but the inherited domain and
    range are kept next to its own, so a domain's `performs` (Component -> Process) does not silently remove a pack's
    `performs` (Role -> Process): the merged predicate takes both, and its description says both readings.
    `replace: true` on the extending definition keeps the old rule (its definition alone). Literal and entity
    ranges never mix: if either side is a literal range, the extending definition is kept as written."""
    mine = dict(mine)
    if mine.pop("replace", False) or not isinstance(base, dict):
        return mine
    lit = lambda r: any(x in LITERALS for x in r)
    md, mr, bd, br = (_as_list(mine.get("domain")), _as_list(mine.get("range")),
                      _as_list(base.get("domain")), _as_list(base.get("range")))
    if not (md and mr and bd and br) or lit(mr) or lit(br):
        return mine
    if set(bd) <= set(md) and set(br) <= set(mr):
        return mine                     # nothing inherited would be lost: the definition stays exactly as written
    mine["domain"] = md + [c for c in bd if c not in md]
    mine["range"] = mr + [c for c in br if c not in mr]
    own, inherited = (mine.get("description") or "").strip(), (base.get("description") or "").strip()
    if inherited and inherited != own:
        mine["description"] = f"{own} Also: {inherited}" if own else inherited
    return mine


def _load_raw(path: Path, seen: tuple = ()) -> dict:
    """Read a schema file and fold in what it extends. The extending file's own names win and keep their order;
    inherited names are appended after them."""
    path = path.resolve()
    if path in seen:
        raise ValueError(f"schema extends itself: {' -> '.join(map(str, seen + (path,)))}")
    raw = yaml.safe_load(path.read_text()) or {}
    for base in raw.get("extends") or []:
        bp = CORE_DIR / f"{base}.yaml" if "/" not in base and not base.endswith(".yaml") else (path.parent / base)
        if not bp.exists():
            raise ValueError(f"{path.name}: extends {base!r}, which is not a shipped schema ({sorted(p.stem for p in CORE_DIR.glob('*.yaml'))}) or a file")
        b = _load_raw(bp, seen + (path,))
        mine_preds = set(raw.get("predicates") or {})
        for k, v in list((raw.get("predicates") or {}).items()):
            if isinstance(v, dict) and k in (b.get("predicates") or {}):
                raw["predicates"][k] = _fold_predicate(v, b["predicates"][k])
        for part in ("classes", "predicates"):
            mine = raw.get(part) or {}
            raw[part] = {**mine, **{k: v for k, v in (b.get(part) or {}).items() if k not in mine}}
        for k, v in (raw.get("predicates") or {}).items():
            # an inherited inverse yields to a predicate the extending file defines under that name (decision 98)
            if k not in mine_preds and isinstance(v, dict) and v.get("inverse") in mine_preds:
                raw["predicates"][k] = {kk: vv for kk, vv in v.items() if kk != "inverse"}
    return raw


def load_schema(path: Path | str) -> Schema:
    s = Schema.model_validate(_load_raw(Path(path)))
    errs = s.validate_self()
    if errs:
        raise ValueError("invalid schema.yaml: " + "; ".join(errs))
    return s


def schema_graph(schema: Schema) -> Graph:
    """rdfs:subClassOf triples; included in every delta so sh:class honours the hierarchy."""
    g = Graph()
    for c, d in schema.classes.items():
        if d.parent:
            g.add((O[c], RDFS.subClassOf, O[d.parent]))
    return g


def _class_or(g: Graph, node, names: list[str]):
    if ANY in names:
        return                          # any class: the structural gate has already checked it is an entity
    if len(names) == 1:
        g.add((node, SH["class"], O[names[0]]))
        return
    items = []
    for n in names:
        b = BNode()
        g.add((b, SH["class"], O[n]))
        items.append(b)
    head = BNode()
    Collection(g, head, items)
    g.add((node, SH["or"], head))


def to_shacl(schema: Schema, completeness: bool = False) -> Graph:
    """Gate shapes (per-candidate, no minCount) or completeness shapes (post-ingest)."""
    g = Graph()
    g.bind("sh", SH)
    g.bind("o", O)
    if completeness:
        for c, d in schema.classes.items():
            if not d.required:
                continue
            shape = O[f"shape/complete/{c}"]
            g.add((shape, RDF.type, SH.NodeShape))
            g.add((shape, SH.targetClass, O[c]))
            for r in d.required:
                ps = BNode()
                g.add((shape, SH.property, ps))
                g.add((ps, SH.path, O[r]))
                g.add((ps, SH.minCount, Literal(1)))
        return g
    for p, d in schema.predicates.items():
        shape = O[f"shape/pred/{p}"]
        g.add((shape, RDF.type, SH.NodeShape))
        g.add((shape, SH.targetSubjectsOf, O[p]))
        _class_or(g, shape, d.domains())
        ps = BNode()
        g.add((shape, SH.property, ps))
        g.add((ps, SH.path, O[p]))
        if d.one_object():
            g.add((ps, SH.maxCount, Literal(1)))
        if d.one_subject():
            inv, path = O[f"shape/inv/{p}"], BNode()
            g.add((inv, RDF.type, SH.NodeShape))
            g.add((inv, SH.targetObjectsOf, O[p]))
            ip = BNode()
            g.add((inv, SH.property, ip))
            g.add((path, SH.inversePath, O[p]))
            g.add((ip, SH.path, path))
            g.add((ip, SH.maxCount, Literal(1)))
        if schema.is_literal_range(p):
            g.add((ps, SH.nodeKind, SH.Literal))
            pats = [LITERAL_PATTERNS[r] for r in d.ranges()]
            if None not in pats:        # a `string` in the range accepts any text (decision 105)
                g.add((ps, SH.pattern, Literal("|".join(f"(?:{x})" for x in pats) if len(pats) > 1 else pats[0])))
            if d.enum:
                head = BNode()
                Collection(g, head, [Literal(v) for v in d.enum])
                g.add((ps, SH["in"], head))
        else:
            g.add((ps, SH.nodeKind, SH.IRI))
            _class_or(g, ps, d.ranges())
    return g
