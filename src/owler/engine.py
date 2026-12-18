"""Engine: wires S0 (mappers) -> S1 (LLM + categorizer) -> alignment -> S2 gate -> DuckDB."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import blocks, changelog, connections, media, tables
from .align import Resolver, norm_alias
from .categorizer import CachingCategorizer, Categorizer, NullCategorizer, yes_prob
from .config import Config
from .embed import Embedder
from .evidence import locate_quote
from .ids import new_id
from .llm import LLM
from .models import Candidate, Outcome, Record, Ref
from .pipeline import (
    CoListedFilter,
    DefinitionShapeFilter,
    ModalityFilter,
    Pipeline,
    QuoteGroundingFilter,
    SelfLoopFilter,
)
from .s1 import S1Extractor
from .s2 import Gate
from .schema import TABULAR, BlocksDef, GlossaryDef, StepsDef
from .sources import cas_put, section_path, store_source
from .store import Store
from .thresholds import effective


def load_mappers(domain: Path):
    f = domain / "mappers.py"
    if not f.exists():
        return None
    spec = importlib.util.spec_from_file_location("owler_domain_mappers", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # trusted: written by the user's coding agent and reviewed (decision 7)
    return mod


@dataclass
class Stats:
    c: Counter = field(default_factory=Counter)
    reasons: Counter = field(default_factory=Counter)
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return {**dict(self.c), "quarantine_reasons": dict(self.reasons), "seconds": round(self.seconds, 2)}


@dataclass
class _Pending:
    """A candidate on its way through the stateful commit steps; each step fills in what the next needs."""
    cand: Candidate
    chunk: dict
    quote: str = ""
    qs: int = 0
    qe: int = 0
    rs: object = None
    ro: object = None
    sid: str = ""
    oid: str = ""
    literal: str | None = None
    obj_cls: str | None = None
    dup: dict | None = None
    rank: float | None = None


class Engine(Store):
    """The write path over a `Store`: mappers, extraction, entity resolution, the gate, the categorizer.
    Readers use `Store` instead (they never load the domain's mappers)."""

    def __init__(self, cfg: Config, *, live: bool = False, replay_only: bool = False,
                 categorizer: Categorizer | None = None, embedder: Embedder | None = None,
                 read_only: bool = False, decision: bool = True):
        super().__init__(cfg, read_only=read_only, embedder=embedder)
        self.mappers = load_mappers(cfg.domain)
        self.resolver = Resolver(self.conn, cfg, self.schema, self.embedder)
        self.gate = Gate(self.schema, self.conn, cfg.domain)
        self.llm = LLM(cfg, self.conn, live=live, replay_only=replay_only)
        self.s1 = S1Extractor(self.llm, self.schema, max_chars=cfg.s1_max_chars, overflow=cfg.s1_overflow)
        # decision=False means "no categorizer at all", also in replay mode (where the cache would otherwise stand in)
        inner = categorizer if (decision and categorizer and categorizer.available) else None
        self.categorizer: Categorizer = (CachingCategorizer(inner, self.conn, live=live, replay_only=replay_only,
                                                             model=cfg.decision_name or "")
                                         if (inner or (replay_only and decision)) else NullCategorizer())
        self._ctx_prefix = ""
        self._in_tx = False
        self._jsonl_pending: list[tuple[str, str, dict]] = []
        self.support_waived = False      # a reviewer accepted the fact: the support floor does not apply (review.py)
        self.backfill_doc_entities()
        self.pipeline = Pipeline([ModalityFilter(), SelfLoopFilter(),
                                  QuoteGroundingFilter(effective(cfg, None, "s1_min_quote_len").value), CoListedFilter(),
                                  DefinitionShapeFilter({p for p, d in self.schema.predicates.items()
                                                         if d.shape == "definition"})])

    def discoverer(self) -> S1Extractor:
        """Extractor for `ingest --discover`: the s1_discoverer role (a larger model finds categories better), or the
        normal extractor when that role is not bound. Its answers are cached under its own model name."""
        if not self.cfg.discover_model or self.cfg.discover_model == self.cfg.llm_model:
            return self.s1
        if getattr(self, "_discover_s1", None) is None:
            dcfg = self.cfg.for_role("s1_discoverer")
            llm = LLM(dcfg, self.conn, live=self.llm.live, replay_only=self.llm.replay_only)
            self._discover_s1 = S1Extractor(llm, self.schema, max_chars=self.cfg.s1_max_chars, overflow=self.cfg.s1_overflow)
        return self._discover_s1

    def close(self) -> None:
        self.conn.close()

    # ---- proposals -----------------------------------------------------------------------------
    def propose(self, kind: str, payload: dict, run_id: str | None) -> str:
        """Record a proposal once. The same (namespace, kind, payload) is never queued twice, whatever its status,
        so `--force` re-ingest and resumed ingests do not inflate the queue or the evaluation."""
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        old = self.conn.execute("SELECT id FROM proposal WHERE namespace=? AND kind=? AND payload=?",
                                (self.cfg.namespace, kind, body)).fetchone()
        if old:
            return old["id"]
        pid = new_id("P")
        self.conn.execute("INSERT INTO proposal(id, namespace, kind, payload, run_id) VALUES(?,?,?,?,?)",
                          (pid, self.cfg.namespace, kind, body, run_id))
        if not self._in_tx:
            self._append_jsonl(pid, kind, payload)
        else:
            self._jsonl_pending.append((pid, kind, payload))
        return pid

    def _append_jsonl(self, pid: str, kind: str, payload: dict) -> None:
        with open(self.cfg.proposals_path, "a") as f:
            f.write(json.dumps({"id": pid, "kind": kind, "status": "pending", **payload}, ensure_ascii=False) + "\n")

    def _quarantine(self, cand: Candidate, reason: str, run_id: str, stats: Stats, extra: dict | None = None) -> Outcome:
        stats.c["quarantined"] += 1
        stats.reasons[reason.split(":")[0]] += 1
        self.propose("quarantine", {
            "reason": reason, "origin": cand.origin, "subject": vars(cand.subject), "predicate": cand.predicate,
            "object": vars(cand.object) if isinstance(cand.object, Ref) else cand.object,
            "quote": cand.quote, "chunk_id": cand.chunk_id, "s1_rank": cand.s1_rank, **(extra or {})}, run_id)
        return Outcome("quarantined", reason)

    # ---- entities ------------------------------------------------------------------------------
    def _create_entity(self, eid: str, cls: str, key: str | None, label: str, vec: list[float] | None, run_id: str):
        emb = vec if (vec is not None and not self.schema.classes[cls].key_pattern) else None
        self.conn.execute(
            "INSERT INTO entity(id, namespace, class, canonical_key, label, run_id, embedding) VALUES(?,?,?,?,?,?,?)",
            (eid, self.cfg.namespace, cls, key, label, run_id, emb))
        for raw in {label, key} - {None}:
            self.conn.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) VALUES(?,?,?)",
                              (eid, norm_alias(raw), raw))

    # ---- the S1 -> S2 loop for one candidate ---------------------------------------------------
    # ---- commit: stateless filters (pipeline.py), then the stateful steps below, first rejection wins -----------
    def commit(self, cand: Candidate, run_id: str, stats: Stats) -> Outcome:
        self._run_id = run_id
        return self._commit(cand, run_id, stats)

    def _commit(self, cand: Candidate, run_id: str, stats: Stats) -> Outcome:
        """One candidate through every check, in order: schema -> grounding (filter chain + quote span) -> entity
        resolution -> gate (structural, SHACL delta, duplicate) -> support (categorizer) -> write. Each step returns a
        rejection reason or None; a reason quarantines the candidate for review."""
        stats.c[f"candidates_{cand.origin}"] += 1
        if cand.gap is not None:
            # Discovery mode: the schema cannot hold this fact. It still has to be factual, not a self loop and
            # quoted from the chunk; then it goes to review as evidence for a schema addition, never to the store.
            chunk = self.conn.execute("SELECT text FROM chunk WHERE id=?", (cand.chunk_id,)).fetchone()
            reason = self.pipeline.reject_reason(cand, chunk["text"]) if chunk else "no_chunk"
            return self._quarantine(cand, reason or "schema_gap", run_id, stats, {"gap": cand.gap})
        reason = self._check_schema(cand, run_id)
        if reason:
            return self._quarantine(cand, reason, run_id, stats)
        p = _Pending(cand, self.conn.execute("SELECT * FROM chunk WHERE id=?", (cand.chunk_id,)).fetchone())
        for step in (self._ground, self._resolve, self._gate, self._support):
            reason = step(p, stats)
            if reason:
                return self._quarantine(cand, reason, run_id, stats)
        return self._write(p, run_id, stats)

    def _check_schema(self, cand: Candidate, run_id: str) -> str | None:
        """Predicate and classes exist; keys follow the key policy (decision 34). Unknown names become schema
        proposals. Normalises `Ref.key` in place."""
        sc = self.schema
        if cand.predicate not in sc.predicates:
            self.propose("schema", {"what": "predicate", "name": cand.predicate}, run_id)
            return "unknown_predicate"
        for r in [cand.subject] + ([cand.object] if isinstance(cand.object, Ref) else []):
            if r.cls not in sc.classes:
                self.propose("schema", {"what": "class", "name": r.cls}, run_id)
                return "unknown_class"
            if sc.classes[r.cls].key_pattern and not (r.key or sc.normalize_key(r.cls, r.label or "")):
                return f"unkeyed_for_keyed_class:{r.cls}"
            if r.key:                   # strict IDs must match; loose handles are normalised
                k = sc.check_key(r.cls, r.key)
                if k is None:
                    return f"bad_key:{r.cls}"
                r.key = k
        return None

    def _ground(self, p: _Pending, stats: Stats) -> str | None:
        """The stateless filter chain, then the quote's exact span in the chunk (the stored quote is the source's)."""
        reason = self.pipeline.reject_reason(p.cand, p.chunk["text"])
        if reason:
            return reason
        span = locate_quote(p.chunk["text"], p.cand.quote or p.chunk["text"][:300])
        if span is None:   # unreachable while QuoteGroundingFilter is in the chain; kept as a guard
            return "quote_not_in_source"
        p.qs, p.qe = span
        p.quote = p.chunk["text"][p.qs:p.qe]
        return None

    def _resolve(self, p: _Pending, stats: Stats) -> str | None:
        """Entity resolution (decision 9, merge guards of decision 55). New entities get ids now, rows at write."""
        c = p.cand
        p.rs = self.resolver.resolve(c.subject.cls, c.subject.key, c.subject.label)
        p.literal = c.object if isinstance(c.object, str) else None
        p.ro = None if p.literal is not None else self.resolver.resolve(c.object.cls, c.object.key, c.object.label)
        p.sid = p.rs.entity_id or new_id("E")
        p.oid = p.literal if p.literal is not None else (p.ro.entity_id or new_id("E"))
        p.obj_cls = None if p.literal is not None else c.object.cls
        return None

    def _authored_conflicts(self, p: _Pending, authored: bool) -> list:
        """Live facts that hold the one value `p` would also claim: on the subject (one object) or on the object
        (one subject), with origin `authored` (`authored=True`) or any other origin (decision 91)."""
        d = self.schema.predicates[p.cand.predicate]
        if not (p.rs.entity_id or p.ro):
            return []
        op = "=" if authored else "<>"
        rows = []
        if d.one_object() and p.rs.entity_id:
            rows += self.conn.execute(
                f"SELECT * FROM assertion WHERE subject=? AND predicate=? AND object<>? AND origin{op}'authored' "
                "AND status='accepted' AND retracted_at IS NULL", (p.sid, p.cand.predicate, p.oid)).fetchall()
        if d.one_subject() and (p.literal is not None or (p.ro and p.ro.entity_id)):
            rows += self.conn.execute(
                f"SELECT * FROM assertion WHERE object=? AND object_is_entity=? AND predicate=? AND subject<>? "
                f"AND origin{op}'authored' AND status='accepted' AND retracted_at IS NULL",
                (p.oid, p.literal is None, p.cand.predicate, p.sid)).fetchall()
        return rows

    def _displace(self, a, run_id: str, by: str) -> None:
        """An extracted fact an authored entry contradicts: retracted and sent to review (decision 91)."""
        ent = lambda eid: self.conn.execute("SELECT class, canonical_key, label FROM entity WHERE id=?",
                                            (eid,)).fetchone()
        s = ent(a["subject"])
        o = ent(a["object"]) if a["object_is_entity"] else None
        ev = self.conn.execute("SELECT quote, chunk_id FROM evidence WHERE assertion_id=? ORDER BY id LIMIT 1",
                               (a["id"],)).fetchone()
        self.conn.execute("UPDATE assertion SET status='retracted', retracted_at=CAST(now() AS TIMESTAMP), reason=? "
                          "WHERE id=?", (f"contradicts_authored: {by}", a["id"]))
        self.propose("quarantine", {
            "reason": "contradicts_authored", "origin": a["origin"], "retracted": a["id"],
            "subject": {"cls": s["class"], "key": s["canonical_key"], "label": s["label"]},
            "predicate": a["predicate"],
            "object": {"cls": o["class"], "key": o["canonical_key"], "label": o["label"]} if o else a["object"],
            "quote": ev["quote"] if ev else None, "chunk_id": ev["chunk_id"] if ev else None,
            "s1_rank": a["s1_rank"], "authored": by}, run_id)

    def _gate(self, p: _Pending, stats: Stats) -> str | None:
        """S2: structural check and SHACL on the 1-hop delta. A fact already accepted only gains evidence.
        Authored entries win over extraction on one-value predicates (decision 91)."""
        c = p.cand
        errs = self.gate.structural(c.subject.cls, c.predicate, p.obj_cls, p.literal)
        if not errs and c.origin != "authored" and self._authored_conflicts(p, authored=True):
            return "contradicts_authored"
        if not errs and c.origin == "authored":
            for a in self._authored_conflicts(p, authored=False):
                self._displace(a, self._run_id, f"{c.subject.display} {c.predicate} "
                                                f"{c.object if isinstance(c.object, str) else c.object.display}")
                stats.c["displaced_by_authored"] += 1
        if not errs:
            errs = self.gate.shacl_delta(p.sid, c.subject.cls, c.predicate,
                                         None if p.literal is not None else p.oid, p.obj_cls, p.literal)
        if not errs and p.rs.entity_id and (p.literal is not None or p.ro.entity_id):
            p.dup = self.conn.execute(
                "SELECT id FROM assertion WHERE subject=? AND predicate=? AND object=? AND status='accepted' "
                "AND retracted_at IS NULL", (p.sid, c.predicate, p.oid)).fetchone()
        if errs and not p.dup:
            kind = "conflict" if any("more than" in e.lower() or "maxcount" in e.lower() for e in errs) else "gate"
            return f"{kind}: {'; '.join(errs)}"
        return None

    def _support(self, p: _Pending, stats: Stats) -> str | None:
        """S1 facts only: the categorizer's P(text states it) must reach `support_min` (per predicate, decision 64,
        else the engine's). Batched per chunk by ingest; computed here for a single commit."""
        c = p.cand
        p.rank = c.s1_rank
        if c.origin != "s1" or c.kind != "fact" or self.support_waived:
            return None
        if not self.categorizer.available:
            stats.c["support_check_skipped"] += 1
            return None
        if p.rank is None:
            self.support_batch(p.chunk["text"], [c])
            p.rank = c.s1_rank
            if p.rank is None:      # the categorizer refused this question
                stats.c["support_check_skipped"] += 1
                return None
        return "low_support" if p.rank < effective(self.cfg, self.schema, "support_min", predicate=c.predicate).value \
            else None

    def _write(self, p: _Pending, run_id: str, stats: Stats) -> Outcome:
        """One transaction: new entities, aliases, merge proposals, the assertion (unless a duplicate), evidence."""
        cand, chunk, quote, qs, qe = p.cand, p.chunk, p.quote, p.qs, p.qe
        rs, ro, sid, oid, literal, dup, rank = p.rs, p.ro, p.sid, p.oid, p.literal, p.dup, p.rank
        loc = json.loads(chunk["locator"])
        anchor = ({"start": loc["start"] + qs, "end": loc["start"] + qe} if loc["type"] == "span"
                  else {"index": loc["index"], "start": qs, "end": qe})
        if "line" in loc:               # code: the quote's line span in the file at its commit (decision 89)
            first = loc["line"] + chunk["text"].count("\n", 0, qs)
            anchor["lines"] = [first, first + quote.count("\n")]
        ctx = chunk["text"][max(0, qs - 40) : qe + 40]
        ctx_hash = hashlib.sha256(ctx.encode()).hexdigest()

        self.conn.execute("BEGIN TRANSACTION")
        self._in_tx, self._jsonl_pending = True, []
        try:
            if dup:
                aid = dup["id"]
                if cand.origin == "authored":    # an authored entry restates it: it is now curated (decision 91)
                    self.conn.execute("UPDATE assertion SET origin='authored' WHERE id=? AND origin<>'authored'",
                                      (aid,))
                seen = self.conn.execute("SELECT 1 FROM evidence WHERE assertion_id=? AND chunk_id=? AND quote=?",
                                         (aid, chunk["id"], quote)).fetchone()
                if seen:
                    self.conn.execute("COMMIT")
                    self._in_tx = False
                    stats.c["duplicate_same_evidence"] += 1
                    return Outcome("duplicate", "same_evidence", aid)
                status = "duplicate"
            else:
                for res, ref, eid in ((rs, cand.subject, sid), (ro, cand.object, oid) if ro else (None, None, None)):
                    if res is None:
                        continue
                    if res.entity_id is None:
                        self._create_entity(eid, ref.cls, res.key, res.label or ref.display, res.vector, run_id)
                        stats.c["entities_created"] += 1
                        if res.how == "propose_new":
                            self.propose("merge", {"new": eid, "near": res.near_id, "similarity": round(res.similarity, 3),
                                                   "label": res.label}, run_id)
                            stats.c["merge_proposals"] += 1
                    elif res.how in ("alias", "embedding", "key") and res.label:
                        self.conn.execute("INSERT OR IGNORE INTO alias(entity_id, norm, raw) VALUES(?,?,?)",
                                          (eid, norm_alias(res.label), res.label))
                        if res.how == "embedding":
                            stats.c["auto_merges"] += 1
                if cand.alias:                  # a glossary name: findable by search and resolution (decision 90)
                    self.conn.execute(
                        "INSERT INTO alias(entity_id, norm, raw, lang, code) VALUES(?,?,?,?,?) ON CONFLICT DO UPDATE "
                        "SET lang=coalesce(excluded.lang, alias.lang), code=excluded.code OR alias.code",
                        (sid, norm_alias(cand.alias["raw"]), cand.alias["raw"], cand.alias.get("lang"),
                         bool(cand.alias.get("code"))))
                aid = new_id("A")
                self.conn.execute(
                    "INSERT INTO assertion(id, namespace, subject, predicate, object, object_is_entity, kind, status,"
                    " valid_from, schema_ver, s1_rank, origin, run_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, self.cfg.namespace, sid, cand.predicate, oid, literal is None, cand.kind,
                     "accepted", cand.valid_from, self.schema.version, rank, cand.origin, run_id))
                status = "accepted"
            self.conn.execute(
                "INSERT INTO evidence(id, assertion_id, source_id, chunk_id, anchor_type, anchor, quote, context_hash)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (new_id("V"), aid, chunk["source_id"], chunk["id"], loc["type"], json.dumps(anchor), quote, ctx_hash))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            self._in_tx, self._jsonl_pending = False, []
            raise
        self._in_tx = False
        for pending in self._jsonl_pending:
            self._append_jsonl(*pending)
        self._jsonl_pending = []
        stats.c["accepted" if status == "accepted" else "duplicate_new_evidence"] += 1
        return Outcome(status, None, aid)

    def support_batch(self, text: str, cands: list[Candidate], context: str = "") -> None:
        """One categorizer pass answers every yes/no question about this chunk; sets cand.s1_rank = P(yes)."""
        todo = [c for c in cands if c.origin == "s1" and c.kind == "fact" and c.s1_rank is None
                and c.predicate in self.schema.predicates]
        if not todo or not self.categorizer.available:
            return
        qs = {}
        for i, c in enumerate(todo):
            o = c.object.display if isinstance(c.object, Ref) else c.object
            claim = self.schema.predicates[c.predicate].sentence(c.predicate, c.subject.display, o)
            qs[f"q{i}"] = {"type": "noul", "instructions": f"Does the text state that {claim}?"}
        sect = f"Section: {context}\n\n" if context else ""
        ans = self.categorizer.decide(self._ctx_prefix + sect + text, qs)
        for i, c in enumerate(todo):
            a = ans[f"q{i}"]
            # the model can refuse one question (e.g. {"error": "max_length_exceeded"} on an over-long chunk):
            # leave the rank unset so `_support` skips the check, as with no categorizer
            c.s1_rank = None if "error" in a else yes_prob(a)

    # ---- triage observations (categorizer) -----------------------------------------------------
    def triage(self, ref: Ref, chunk_id: str, text: str, run_id: str, stats: Stats) -> None:
        t = self.schema.classes[ref.cls].triage
        if not t or not self.categorizer.available:
            if t:
                stats.c["triage_skipped"] += 1
            return
        limit = self.cfg.triage_max_chars
        if len(text) > limit:
            stats.c["triage_truncated"] += 1
            stats.c["triage_truncated_chars"] += len(text) - limit
        ans = self.categorizer.decide(text[:limit], {"t": {"type": "choice", "instructions": t["question"],
                                                         "criteria": t["options"]}})["t"]
        label, p = ans["choice"], float(ans["probabilities"][ans["choice"]])
        cand = Candidate(ref, t["predicate"], label, quote=text[:300], origin="s1", kind="observation",
                         s1_rank=p, chunk_id=chunk_id)
        if p < effective(self.cfg, self.schema, "triage_min").value:
            self._quarantine(cand, "low_triage_confidence", run_id, stats)
        else:
            self.commit(cand, run_id, stats)

    # ---- ingestion -----------------------------------------------------------------------------
    def ingest_bytes(self, data: bytes, uri: str, kind: str, force: bool = False, discover: bool = False,
                     origin: dict | None = None) -> dict:
        """`origin` says where the bytes came from (a file path, a connection, a repo at a commit), kept in the run's
        parameters so `owler drift` can compare the store with the source's current state (decision 88)."""
        spec = self.schema.sources.get(kind)
        if not spec:
            raise ValueError(f"source kind {kind!r} not in schema.yaml sources: {list(self.schema.sources)}")
        mapper = getattr(self.mappers, spec.mapper) if spec.mapper else None
        doc_fn = getattr(self.mappers, spec.doc_entity) if spec.doc_entity else None
        t0 = time.time()
        stats = Stats()
        source_id, created = store_source(self.cfg, self.conn, self.cfg.namespace, None, data, kind, spec.format,
                                          uri, new_id)
        if not created and not force and self._ingest_finished(source_id, uri, kind):
            return {"source_id": source_id, "status": "unchanged", **stats.as_dict()}
        resumed = not created and not force
        run_id = new_id("R")
        self.conn.execute("INSERT INTO run(id, kind, params) VALUES(?,?,?)",
                          (run_id, "ingest", json.dumps({"uri": uri, "kind": kind, "source_id": source_id,
                                                         **({"origin": origin} if origin else {}),
                                                         **({"discover": True, "model": self.discoverer().llm.cfg.llm_model}
                                                            if discover else {})})))
        chunks = self.conn.execute("SELECT * FROM chunk WHERE source_id=? ORDER BY ord", (source_id,)).fetchall()
        doc_ref = doc_fn(uri, chunks[0]["text"]) if (doc_fn and chunks) else None
        # coreference context for the categorizer: "This decision ..." only makes sense with the document title
        head = next((ln.strip() for ln in chunks[0]["text"].splitlines() if ln.strip()), "") if chunks else ""
        self._ctx_prefix = f"Document: {head}\n\n" if (doc_ref and head) else ""
        log_facts = self._changelog_candidates(data, chunks, stats) if spec.changelog else {}
        if spec.steps:
            for cid, cs in self._steps_candidates(data, chunks, spec.steps, stats).items():
                log_facts.setdefault(cid, []).extend(cs)
        if spec.ossie:
            for cid, cs in self._ossie_candidates(data, chunks, stats).items():
                log_facts.setdefault(cid, []).extend(cs)
        if spec.glossary:
            for cid, cs in self._glossary_candidates(data, chunks, spec.glossary, stats).items():
                log_facts.setdefault(cid, []).extend(cs)
        if spec.format == "email":
            for cid, cs in self._email_candidates(data, chunks, stats).items():
                log_facts.setdefault(cid, []).extend(cs)
        text_all = data.decode("utf-8", errors="replace") if spec.sections else ""
        for ch in chunks:
            stats.c["chunks"] += 1
            rec = Record(kind, ch["text"], ch["ord"], uri,
                         data=json.loads(ch["text"]) if spec.format in TABULAR else None)
            cands: list[Candidate] = list(mapper(rec)) if mapper else []
            if spec.map:
                cands += tables.candidates(spec.map, rec)          # declarative rows to facts (decision 80)
            cands += log_facts.get(ch["id"], [])
            s1_text = ch["text"]
            ctx = ""
            if spec.sections:              # decision 102: the headings this chunk sits under, as context
                loc = json.loads(ch["locator"])
                if loc.get("type") == "span":
                    ctx = " > ".join(section_path(text_all, loc["start"]))
            if spec.blocks:
                bf = blocks.facts(ch["text"], spec.blocks.arrows if isinstance(spec.blocks, BlocksDef) else None)
                cands += [Candidate(Ref("Component", label=f.subject), f.predicate, Ref("Component", label=f.object),
                                    quote=f.quote, origin="s0") for f in bf]
                stats.c["block_facts"] += len(bf)
                s1_text = blocks.hide(ch["text"])          # the extractor never reads diagram code or trees
            if spec.s1:
                s1x = self.discoverer() if discover else self.s1
                before = (s1x.bad_outputs, s1x.windows_extra, s1x.truncated_chunks, s1x.truncated_chars)
                calls, hits = s1x.llm.calls, s1x.llm.hits
                for preds in spec.s1_passes():         # one prompt per pass (decision 97)
                    cands += s1x.extract(s1_text, doc_ref, preds, discover, ctx)
                stats.c["s1_chunks"] += 1
                stats.c["s1_model_calls"] += s1x.llm.calls - calls       # live calls (cache hits counted apart)
                stats.c["s1_cache_hits"] += s1x.llm.hits - hits
                after = (s1x.bad_outputs, s1x.windows_extra, s1x.truncated_chunks, s1x.truncated_chars)
                for name, b, a in zip(("s1_bad_output", "s1_windows_extra", "s1_truncated_chunks", "s1_truncated_chars"),
                                      before, after):
                    if a > b:
                        stats.c[name] += a - b
            if spec.authored:                # reviewed entries, not extraction (decision 91)
                for c in cands:
                    if c.origin == "s0":
                        c.origin = "authored"
            subjects = {}
            self.support_batch(ch["text"], cands, ctx)
            for c in cands:
                c.chunk_id, c.source_id = ch["id"], source_id
                out = self.commit(c, run_id, stats)
                if out.status in ("accepted", "duplicate") and c.origin in ("s0", "authored"):
                    subjects[(c.subject.cls, c.subject.key or c.subject.label)] = c.subject
            for ref in subjects.values():
                self.triage(ref, ch["id"], ch["text"], run_id, stats)
        stats.seconds = time.time() - t0
        self._record_doc_entity(source_id, doc_ref)
        self.conn.execute("UPDATE run SET stats=? WHERE id=?", (json.dumps(stats.as_dict()), run_id))
        return {"source_id": source_id, "run_id": run_id, "status": "resumed" if resumed else "ingested",
                **stats.as_dict()}

    def _record_doc_entity(self, source_id: str, ref: Ref | None) -> None:
        """Which entity this document defines (its kind's `doc_entity` mapper), kept on the source row so readers
        (contradictions) never run domain code. '' = the kind has a doc_entity mapper but no entity matched."""
        eid = self.find_entity(ref.cls, ref.key, ref.label) if ref else None
        self.conn.execute("UPDATE source SET doc_entity=? WHERE id=?", (eid or "", source_id))

    def backfill_doc_entities(self) -> int:
        """Stores ingested before `source.doc_entity` existed: compute it once, from the first chunk."""
        if self.read_only or self.mappers is None:
            return 0
        n = 0
        for s in self.conn.execute("SELECT id, uri, kind FROM source WHERE namespace=? AND doc_entity IS NULL",
                                   (self.cfg.namespace,)).fetchall():
            spec = self.schema.sources.get(s["kind"])
            fn = getattr(self.mappers, spec.doc_entity, None) if spec and spec.doc_entity else None
            first = self.conn.execute("SELECT text FROM chunk WHERE source_id=? ORDER BY ord LIMIT 1",
                                      (s["id"],)).fetchone()
            self._record_doc_entity(s["id"], fn(s["uri"], first["text"]) if (fn and first) else None)
            n += 1
        return n

    def _changelog_candidates(self, data: bytes, chunks, stats: Stats) -> dict[str, list[Candidate]]:
        """Changelog facts (decision 56) grouped by the chunk that holds each quote line."""
        sc = self.schema
        refs = {}
        if "mentions" in sc.predicates:
            refs = {c: sc.classes[c].key_pattern for c in sc.predicates["mentions"].ranges()
                    if c in sc.classes and sc.classes[c].key_pattern}
        spans = [(json.loads(ch["locator"]), ch["id"]) for ch in chunks]
        out: dict[str, list[Candidate]] = {}
        for f in changelog.facts(data.decode("utf-8"), refs):
            cid = next((i for loc, i in spans if loc["type"] == "span" and loc["start"] <= f.pos
                        and f.pos + len(f.quote) <= loc["end"]), None)
            if cid is None:
                stats.c["changelog_unplaced"] += 1
                continue
            rel = Ref("Release", key=f.release)
            obj = (Ref("Release", key=f.value) if f.predicate == "follows"
                   else Ref(f.cls, key=f.value) if f.predicate == "mentions" else f.value)
            out.setdefault(cid, []).append(Candidate(rel, f.predicate, obj, quote=f.quote, origin="s0"))
            stats.c["changelog_facts"] += 1
        return out

    def _ossie_candidates(self, data: bytes, chunks, stats: Stats) -> dict[str, list[Candidate]]:
        """An Ossie model's datasets, fields, metrics and joins (decision 95), grouped by chunk."""
        from . import ossie
        spans = [(json.loads(ch["locator"]), ch["id"]) for ch in chunks]
        out: dict[str, list[Candidate]] = {}
        for subj, pred, obj, quote, pos, alias in ossie.model_facts(data.decode("utf-8")):
            if pred not in self.schema.predicates:
                continue                                    # alsoKnownAs only with the glossary pack
            cid = next((i for loc, i in spans if loc["type"] == "span" and loc["start"] <= pos
                        and pos + len(quote) <= loc["end"]), None)
            if cid is None:
                stats.c["ossie_unplaced"] += 1
                continue
            o = Ref(obj[0], label=obj[1]) if isinstance(obj, tuple) else obj
            out.setdefault(cid, []).append(Candidate(Ref(subj[0], label=subj[1]), pred, o, quote=quote, origin="s0",
                                                     alias=alias))
            stats.c["ossie_facts"] += 1
        return out

    def _email_candidates(self, data: bytes, chunks, stats: Stats) -> dict[str, list[Candidate]]:
        """Header facts of a rendered email (decision 111), grouped by the chunk that holds each header line."""
        from . import media
        spans = [(json.loads(ch["locator"]), ch["id"]) for ch in chunks]
        out: dict[str, list[Candidate]] = {}
        for f in media.email_facts(data.decode("utf-8")):
            cid = next((i for loc, i in spans if loc["type"] == "span" and loc["start"] <= f.pos
                        and f.pos + len(f.quote) <= loc["end"]), None)
            if cid is None:
                stats.c["email_unplaced"] += 1
                continue
            subj = Ref("Correspondent", key=f.message) if f.predicate == "displayName" else Ref("Message", key=f.message)
            obj = Ref(f.cls, key=f.value) if f.cls and f.predicate != "displayName" else f.value
            out.setdefault(cid, []).append(Candidate(subj, f.predicate, obj, quote=f.quote, origin="s0"))
            stats.c["email_facts"] += 1
        return out

    def _glossary_candidates(self, data: bytes, chunks, spec, stats: Stats) -> dict[str, list[Candidate]]:
        """Definitions and other names from a glossary (decision 90), grouped by the chunk that holds each quote."""
        from . import glossary
        cls = spec.cls if isinstance(spec, GlossaryDef) else "Concept"
        spans = [(json.loads(ch["locator"]), ch["id"]) for ch in chunks]
        out: dict[str, list[Candidate]] = {}
        for f in glossary.facts(data.decode("utf-8")):
            cid = next((i for loc, i in spans if loc["type"] == "span" and loc["start"] <= f.pos
                        and f.pos + len(f.quote) <= loc["end"]), None)
            if cid is None:
                stats.c["glossary_unplaced"] += 1
                continue
            ref = Ref(cls, key=self.schema.extract_key(cls, f.term), label=f.term)
            out.setdefault(cid, []).append(Candidate(ref, f.predicate, f.value, quote=f.quote, origin="s0",
                                                     alias=f.alias))
            stats.c["glossary_facts"] += 1
        return out

    def _steps_candidates(self, data: bytes, chunks, spec, stats: Stats) -> dict[str, list[Candidate]]:
        """Ordered Step facts from numbered procedures (decision 84), grouped by the chunk that holds each quote."""
        from . import steps
        heading = spec.heading if isinstance(spec, StepsDef) else None
        spans = [(json.loads(ch["locator"]), ch["id"]) for ch in chunks]
        out: dict[str, list[Candidate]] = {}
        for f in steps.facts(data.decode("utf-8"), heading):
            cid = next((i for loc, i in spans if loc["type"] == "span" and loc["start"] <= f.pos
                        and f.pos + len(f.quote) <= loc["end"]), None)
            if cid is None:
                stats.c["steps_unplaced"] += 1
                continue
            obj = Ref(f.object[0], label=f.object[1]) if isinstance(f.object, tuple) else f.object
            out.setdefault(cid, []).append(Candidate(Ref(f.subject[0], label=f.subject[1]), f.predicate, obj,
                                                     quote=f.quote, origin="s0"))
            stats.c["step_facts"] += 1
        return out

    def _ingest_finished(self, source_id: str, uri: str, kind: str) -> bool:
        """True when an ingest run for this source wrote its stats (runs are only finished at the very end).
        Runs recorded before `source_id` was stored in params are matched by (uri, kind) of the same content."""
        return self.conn.execute(
            "SELECT 1 FROM run WHERE kind='ingest' AND stats IS NOT NULL AND ("
            " json_extract_string(params, '$.source_id') = ? OR (json_extract_string(params, '$.source_id') IS NULL"
            " AND json_extract_string(params, '$.uri') = ? AND json_extract_string(params, '$.kind') = ?)) LIMIT 1",
            (source_id, uri, kind)).fetchone() is not None

    def ingest_file(self, path: Path, kind: str, force: bool = False, discover: bool = False) -> dict:
        path = Path(path)
        return self._ingest_original(path.read_bytes(), f"file:{path.name}", path.suffix, kind, force, discover,
                                     {"type": "file", "path": str(path.resolve())})

    def ingest_blob(self, blob, kind: str, force: bool = False, discover: bool = False) -> dict:
        """One object read from a bucket (decision 112, blobs.py): URI `s3://bucket/key`; the bytes go to the
        content-addressed store like a file's, the origin keeps the connection and URL for `owler drift`."""
        return self._ingest_original(blob.data, blob.url, Path(blob.name).suffix, kind, force, discover, blob.origin)

    def _ingest_original(self, data: bytes, uri: str, suffix: str, kind: str, force: bool, discover: bool,
                         origin: dict) -> dict:
        spec = self.schema.sources.get(kind)
        if spec and spec.format in media.MEDIA_FORMATS:      # decision 111: the store keeps the text rendition
            r = render_file(self.cfg, spec, data, suffix)
            origin = {**origin, "original_sha256": cas_put(self.cfg, data), "converter": r.converter}
            out = self.ingest_bytes(r.data, uri, kind, force, discover, origin=origin)
            return {**out, "format": spec.format, "rendered": r.notes}
        return self.ingest_bytes(data, uri, kind, force, discover, origin=origin)

    def ingest_db(self, conn: connections.Connection, kind: str, force: bool = False, discover: bool = False) -> dict:
        """Run a `format: sql` source's query on a connection, read-only, and ingest the result (decision 81). The
        rows are stored as a canonical JSONL snapshot, so evidence re-verifies against what was read, not against a
        database that may have changed since; new data gives a new source."""
        spec = self.schema.sources.get(kind)
        if not spec or spec.format != "sql":
            raise ValueError(f"source kind {kind!r} is not a `format: sql` source in schema.yaml")
        data = connections.snapshot(connections.fetch(conn, spec.query))
        r = self.ingest_bytes(data, f"db:{conn.name}/{kind}", kind, force, discover,
                              origin={"type": "db", "connection": conn.name, "kind": conn.kind,
                                      **({"path": str(Path(conn.path).expanduser().resolve())} if conn.path else {})})
        return {**r, "rows": data.count(b"\n")}

    def ingest_code(self, repo: Path, kind: str, globs: list[str], commit: str = "HEAD", force: bool = False,
                    discover: bool = False) -> list[dict]:
        """Files of a repository at a pinned commit (decision 89): one source per file, URI
        `git:<repo>@<sha12>:<path>`; evidence carries the quote's lines, and the blob is the file at that commit."""
        spec = self.schema.sources.get(kind)
        if not spec or spec.format != "code":
            raise ValueError(f"source kind {kind!r} is not a `format: code` source in schema.yaml")
        repo = Path(repo).resolve()
        sha, files = git_files(repo, globs, commit)
        out = []
        for path, data in files:
            r = self.ingest_bytes(data, f"git:{repo.name}@{sha[:12]}:{path}", kind, force, discover,
                                  origin={"type": "git_file", "repo": str(repo), "commit": sha, "path": path})
            out.append({"file": path, **r})
        return out

    def ingest_git(self, repo: Path, kind: str = "git_log", force: bool = False) -> dict:
        repo = Path(repo)
        out, head = git_log_bytes(repo)
        return self.ingest_bytes(out, f"git:{repo.resolve().name}@{head[:12]}", kind, force,
                                 origin={"type": "git", "repo": str(repo.resolve()), "commit": head})


def render_file(cfg: Config, spec, data: bytes, suffix: str = "") -> media.Rendition:
    """The text rendition of a file of a rendered format (decision 111); audio uses the profile's transcriber."""
    transcriber = None
    if spec.format == "audio":
        from .roles import load_models
        m = load_models(Path(cfg.models_file) if cfg.models_file else None, home=cfg.home)
        transcriber = m.engine("transcriber") if m else None
    key = (hashlib.sha256(data).hexdigest(), spec.format, suffix.lower(), json.dumps(
        [spec.ocr, spec.sheets, spec.header_row, transcriber.model_dump() if transcriber else None], sort_keys=True))
    if key not in _RENDERED:              # the agent harness's prompt pass and the ingest convert a file once
        if len(_RENDERED) >= 64:
            _RENDERED.pop(next(iter(_RENDERED)))
        _RENDERED[key] = media.render(spec.format, data, spec, suffix.lower(), transcriber)
    return _RENDERED[key]


_RENDERED: dict[tuple, media.Rendition] = {}


def git_files(repo: Path, globs: list[str], commit: str = "HEAD") -> tuple[str, list[tuple[str, bytes]]]:
    """(full commit sha, [(path, bytes)]) for the files at `commit` whose path matches one of `globs` (fnmatch;
    `**/` also matches the top folder). Binary files (not UTF-8) are skipped."""
    import fnmatch
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{commit}^{{commit}}"],
                         capture_output=True, check=True, text=True).stdout.strip()
    names = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", sha],
                           capture_output=True, check=True, text=True).stdout.splitlines()
    pats = [g for p in globs for g in ([p, p[3:]] if p.startswith("**/") else [p])]
    out = []
    for n in sorted(names):
        if any(fnmatch.fnmatchcase(n, p) for p in pats):
            data = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{n}"], capture_output=True,
                                  check=True).stdout
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            out.append((n, data))
    return sha, out


def git_log_bytes(repo: Path) -> tuple[bytes, str]:
    """The log `ingest-git` reads (one record per commit, no merges) and the HEAD it was read at."""
    fmt = "%x1e%H%x1f%an%x1f%ae%x1f%aI%x1f%s%x1f%b"
    out = subprocess.run(["git", "-C", str(repo), "log", "--no-merges", f"--format={fmt}"],
                         capture_output=True, check=True).stdout
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, check=True,
                          text=True).stdout.strip()
    return out, head
