# Owler: council adjudication

Status: 2026-11-08. Sources: `docs/initial-council-research/`.
Scope rule: this file records **decisions about the ontology design**. Architecture and tech-stack choices are **OPEN** and live in `open-decisions.md`. Papers worth chasing, tied to decisions, are in `references.md`.

Labels. Core prompt (frontier features, S1/S2, primitives): **A** Gemini, **B** GPT, **C** Qwen, **D** DeepSeek, **E** Grok. Cost follow-up: **F** Gemini, **G** Grok, **H** GPT. The four papers/repos/metrics answers were used only as a metrics source and are not scored.

Machine (measured): Apple M4 Max, 36 GB unified memory, macOS, no CUDA. Offline, solo.

---

## 1. Adjudication summary

### Scorecard (1-5)

| | C1 Fidelity | C2 Build | C3 Coherence | C4 Domain | C5 Evidence | C6 Eval | Note |
|---|---|---|---|---|---|---|---|
| A | 3 | 3 | 4 | 2 | 2 | 3 | Clean S1/S2 diagram. Invented probability example, thin primitives. |
| B | 5 | 3 | 4 | 3 | 3 | 4 | Best primitives (assertion vs evidence vs observation, bitemporal). Six stores is over-built. |
| C | 3 | 2 | 3 | 2 | 2 | 2 | Buzzwords ("Semantic Firewall", EvoOntology); nothing installable. |
| D | 4 | 2 | 3 | 2 | 4 | 2 | Only real S1 theory (Conceptual Spaces). Honest that most production GraphRAG has no formal ontology. |
| E | 4 | 2 | 3 | 2 | 3 | 4 | Good evaluation framing (downstream metrics). Abstract. |
| F | 3 | 3 | 4 | 2 | 2 | 2 | Tiering right; invented savings numbers; assumes CUDA tooling. |
| G | 3 | 3 | 4 | 2 | 3 | 3 | "Structured data first" and "freeze the schema" are good. |
| H | 4 | 3 | 4 | 2 | 3 | 3 | Lazy construction, canonical entity registry. Routing volumes flagged as illustrative. |

No answer maps to software projects (C4 <= 3); that mapping is done here.

### Consensus ledger

| AGREED | DISPUTED | UNSUPPORTED (quarantine, do not build on this) |
|---|---|---|
| S1 proposes, S2 disposes | D1 What S1 is | Gemini's "~10-20x" / "~90%" cost factors (F) |
| Provenance and source pointers are first-class | D2 Add a System 0? | "Zero discard rate" from constrained decoding (F) |
| Deterministic mapping first for tabular data | D3 OWL-DL reasoners vs lighter validation | AstraZeneca BIKG / Airbus Skywise as proof (D) |
| SHACL for constraints | D4 Auto-commit vs propose-only schema evolution | EvoOntology, Large Ontology Models, ontology-as-kernel, Neo4j Ontology Graph Spec |
| Temporal marker on facts | D5 Storage topology | "178-paper survey", "Oct 2026 EMNLP" as stated by B (unverified) |
| Schema changes are versioned | D6 Ontology-first vs induction-first | Self-reported LLM confidence used as probability (A, C) |
| Embeddings for alignment, top-k before any LLM | D7 Primitive count | "Semantic Firewall", "Neuro-Symbolic Aligner" as products (C) |
| Ontology exposed to agents via MCP | D8 Frontier-API tier vs fully local | Cloud-model tier in the offline path |

### Verdicts

**D1. What S1 is.** S1 is embeddings plus a small instruct LLM. D's Conceptual Spaces (quality dimensions) cost modelling effort with no demonstrated payoff on software artifacts. D's useful kernel is that a class has a soft region, which gives typicality and "atypical member" flags. Refinement: S1 typicality is computed against accepted instances of a class; the exact estimator (centroid+radius vs k-NN density vs SVDD) is an OPEN experiment (see `open-decisions.md`), and quality dimensions are dropped.

**D2. System 0.** B is right. Most software facts are exact (git, issue JSON, CI logs, `#123`, SHAs, paths); an LLM is slower and less reliable there. Refinement: a deterministic S0 stage runs before S1, and S0 identifier joins run before any S1 alignment.

**D3. OWL-DL reasoning.** The MVP constraints are closed-world checks (an ADR needs a status, a PR needs an author). SHACL covers them; RDFS/OWL-RL covers the little inference needed (subclass, transitivity of `dependsOn`). Refinement: no OWL-DL reasoner in the MVP.

**D4. Auto-commit vs propose-only.** Propose-only. A silent semantic change corrupts every dependent query. Refinement: schema changes are `SchemaProposal` records requiring explicit accept, each regression-tested against the competency questions.

**D5. Storage topology.** Six stores fail the solo test. Refinement: one system of record, with any graph/vector structures derived from it. Which engines is OPEN.

**D6. Ontology-first vs induction-first.** Free induction on a repo yields near-duplicate classes (`Bug`/`Defect`/`Problem`). Refinement: hand-write a seed schema of ~15 classes reusing PROV-O, schema.org and Dublin Core terms; S1 proposes only deltas.

**D7. Primitive count.** B's Observation, Context, Process and Capability fold into smaller things. Refinement: use the list in section 4; Observation becomes `assertion.kind`, Context becomes `scope`, Capability becomes Tool contract.

**D8. Frontier-API tier.** Offline is a hard constraint. Refinement: the arbitration tier is a larger local model; any cloud API is off by default and logged if enabled.

### Corrections adopted from the external critique (2026-11-08)

Adopted as design rules (they are correctness issues, not stack choices):
- **Validate the delta, not the graph.** The first draft re-validated the whole accepted graph per candidate, which is O(N) per insert. The gate validates the candidate plus its neighbourhood against the shapes targeted by its class/predicate.
- **Provenance must survive edits.** `{path, line}` drifts. Locators store the immutable revision (git blob SHA or content hash) plus a stable anchor (AST node name, markdown header slug, or char-offset range) plus a short context hash.

Everything else in the critique is a stack or sizing claim and is treated as an open decision.

---

## 2. Refined position

**Frontier features that survived (5)**
1. **Assertion-level evidence.** Every fact points to a source location; answers "why does Owler say X depends on Y?" with a citation.
2. **Bitemporal assertions** (valid time + recorded time). Git history supplies valid time; "what did we believe at release 1.4?" works.
3. **Propose-only schema evolution with competency-question regression.** Catches terminology drift without breaking queries.
4. **Typed S1-to-S2 candidates with typicality.** Candidates are objects, not prompts; they drive issue triage, duplicate detection, ADR status.
5. **Agent-native tool contracts.** Schema-derived tools let a coding agent ask "which ADR governs this module?" and get cited answers.

**Where S1 helps and where it must not be trusted**

| Trust S1 for | Never trust S1 for |
|---|---|
| Candidate triples from prose | Committing anything (S2 + human gate decide) |
| Issue/PR type triage (bug, feature, regression) | Identity merges, other than exact-ID matches (S0) |
| Dedupe and alignment shortlists (top-k) | Valid time and status (negation: "we decided NOT to") |
| Mention-linking proposals; retrieval | Counting, cardinality, aggregation |
| NL-to-query drafts (S2 parses and validates) | Its own confidence (uncalibrated; ranking only) |
| Captions of screenshots/diagrams | Diagram edges or speaker attribution as fact (stored as `observation`, never auto-accepted) |

**Bridge pipeline.** Software artifacts share join keys (issue/PR numbers, SHAs, paths, handles), so the bridge is mostly deterministic:

`source -> S0 parse (unit + locator + hash) -> S0 join-key mentions -> S1 candidates (schema-constrained) -> alignment to entity registry (exact key -> embedding top-k -> LLM tie-break) -> S2 gate on the delta (shapes + rules + scope) -> accept / quarantine / review queue -> derived views`

Tabular rows enter at S0 and skip S1 for their own columns. Prose, OCR/ASR output and image captions enter as chunks with locators.

**Quality metrics (5)**

| Metric | Measured by | Pass |
|---|---|---|
| Provenance completeness | % accepted assertions whose locator resolves and whose quote matches on re-read | 100% |
| Constraint health | SHACL pass rate of accepted assertions; violations per 1k | 100% / 0 hard, <= 5 soft per 1k |
| Extraction quality | Precision/recall vs gold, per source type | P >= 0.85, R >= 0.60 |
| Competency coverage | CQs returning the gold answer with citations, of 25 | >= 20 |
| S1 usefulness | Top-1 type accuracy; top-3 recall of correct entity | >= 0.80; >= 0.90 |

---

## 3. Project plan

**Goal.** Build Owler, a local-first system that ingests a software project's tabular artifacts (git, issues, PRs, CI) and unstructured ones (docs, ADRs, chat, transcripts, screenshots). It turns them into evidence-backed, time-stamped assertions under a small versioned schema. A fast S1 proposes, a deterministic S2 gates, a human accepts schema changes. It answers with citations, offline, on this one machine.

**In scope:** one repo plus exported issues/PRs, markdown docs and ADRs, text chat exports, transcripts, OCR'd screenshots, CLI/agent query interface.
**Out of scope:** live sync, multi-user, web UI, code-level semantic analysis (AST call graphs), OWL-DL, fine-tuning, multi-repo.

| Phase | Deliverable | Exit criterion | Days* | Risk retired |
|---|---|---|---|---|
| 0 Spike | Local S1 extracting from 20 issues into the system of record; model bake-off | >= 60% valid candidates under schema-constrained output | 3-4 | Local S1 too weak/slow |
| 1 Vertical slice | S0 ingest of git + issues + PRs; seed schema; delta gate; `ask` with citations | 15 of 25 CQs pass; provenance 100% | 7-8 | Core data model and gate |
| 2 Unstructured | ADRs/docs/chat, alignment, review queue | P >= 0.85 on gold; link recall@3 >= 0.90 | 8 | Structured-to-unstructured bridge |
| 3 Evolve + serve | Schema proposals + CQ regression; typicality; agent tool interface; eval harness; smoke test | Definition of Done | 6-7 | Drift; agent usefulness |
| 4 Media (optional) | Transcripts, screenshots/diagrams | Gold slices meet thresholds | 5-6 | Multimodal reliability |

*Two estimates exist: 25 days (original) and 32 days (critique, with media as its own phase). Treat 25 as the core and 5-6 more for media; revisit after Phase 0.

**Non-goals.** Universal ontology; upper ontology (BFO/DOLCE); probabilistic logic; auto-merge of entities; GUI; cloud sync; novelty claims.

**Definition of Done.** All five metrics meet thresholds on the gold set; `owler smoke` passes offline; one dogfood project of >= 300 issues is ingested; every answer carries a resolvable citation; rolling back to a prior schema version reproduces the old graph.

---

## 4. Core primitives

| Primitive | Layer | Minimal fields | Why | When |
|---|---|---|---|---|
| Concept/Class | Representation | iri, label, aliases, definition, parent, schema_ver | Typed vocabulary; ~15 seed classes (Repo, Commit, File, Issue, PR, Person, Component, Decision, Meeting, Release, CIRun, Document) | MVP |
| Property/Relation | Representation | iri, domain, range, cardinality, gloss | Typed edges (`fixes`, `supersedes`, `dependsOn`, `decidedIn`) | MVP |
| Instance | Representation | iri, class, canonical_key, aliases | Stable identity (issue #123, SHA) | MVP |
| Assertion (quad) | Representation | id, s, p, o, kind{fact,observation,inferred}, status, scope | Unit of knowledge, separable from entity and evidence | MVP |
| Provenance | Storage | extractor{run, model, prompt_hash, tier}, derived_from | "Who or what said so?" (PROV-O vocabulary) | MVP |
| Source pointer | Storage | source_id, revision (blob SHA/hash), anchor{type,value}, context hash, locator{line/page/t_start-t_end/bbox}, quote | Verifiable evidence that survives edits | MVP |
| Temporal marker | Representation | valid_from, valid_to, recorded_at, retracted_at | Bitemporal history | MVP |
| Embedding vector | Storage | owner_id, model, dim, vec | Alignment, retrieval, typicality | MVP |
| Extraction candidate | Process | cand_id, draft assertion, s1_rank, status | The S1-to-S2 contract object | MVP |
| Alignment decision | Process | cand_id, outcome{reuse,extend,new}, target, reason | Prevents vocabulary sprawl | MVP |
| SHACL shape | Representation | shape_id, target_class, constraints | Closed-world gate | MVP |
| S2 axiom/rule | Process | id, kind{rdfs,owl-rl,py-rule}, body | Checks SHACL cannot express (<= 10 rules) | MVP |
| S1 prototype/region | Representation | class, estimator, members/params | Typicality and outlier flags; estimator OPEN | MVP-lite (Phase 3) |
| Schema card | Interaction | schema_ver, class/property slice, examples | Compact view constraining the LLM prompt | MVP |
| Tool contract | Interaction | name, input schema, query template, required evidence | Agent-facing operations | Phase 3 |

**Dropped for the MVP:** Observation/Context/Capability as separate types (folded in); Process and Action graph; upper ontology; Conceptual Spaces quality dimensions; probability calculus (status + rank score instead); a meta-ontology of the ontology (a `schema_version` table and change log suffice); OWL-DL axioms; Semantic Firewall.

---

## 5. Logical architecture (tech-neutral)

```
Sources -> S0 PARSE (units, locators, hashes, join keys)
              |-- tabular -> direct mapper (no LLM) --\
              '-- prose/media -> S1 EXTRACT (constrained) -> candidates
                                                            |
                                    ALIGN (exact key -> top-k -> tie-break)
                                                            |
                                    S2 GATE (delta shapes + rules)
                                       accept |        | quarantine / review
                                  SYSTEM OF RECORD     PROPOSAL QUEUE
                                  + derived graph/vec  (human accept, CQ regression)
                                        |
                          QUERY / AGENT INTERFACE -> CLI
```

Concrete technology per box, alternatives and rejections are **OPEN**: see `open-decisions.md`.

**Data model (shape, not engine).** `assertion(id, s, p, o, o_type, scope, kind, status, valid_from, valid_to, recorded_at, retracted_at, schema_ver, s1_rank, run_id)`; `evidence(assertion_id, source_id, revision, anchor_type, anchor_value, context_hash, locator, quote)`; `source(id, uri, kind, revision, sha256, ingested_at)`; `schema_proposal(id, proposed_class|predicate, evidence_quote, exemplar_embedding, status, created_at)`. Accepted assertions project to quads `(s, p, o, g=urn:owler:a:<id>)`, so the graph name keys back to evidence and time. Nothing is overwritten: new evidence supersedes via `retracted_at`.

**S1 to S2 loop (pseudo-code)**
```python
for cand in extract(chunk, schema_card(slice_for(chunk))):   # S1, constrained output
    if not source_unchanged(cand.evidence):  quarantine(cand); continue
    cand.typicality = typicality(cand)           # estimator OPEN
    match = align(cand)                          # exact key -> top-k -> tie-break
    if match.outcome == "new_class":
        queue_schema_proposal(cand); continue    # never auto-extends the schema
    delta = neighbourhood(cand)                  # candidate + related quads only
    report = validate(delta, shapes_for(cand.cls)) + rules(delta)
    if report.hard_violations:  quarantine(cand, report); continue
    if cand.kind != "fact" or cand.s1_rank < T:  review_queue(cand); continue
    commit(cand)                                 # assertion + evidence + run_id, atomic
```

**Bridge (pseudo-code)**
```python
def ingest(source):
    for unit in s0_parse(source):                # row | chunk | segment | OCR block
        loc = locator(unit, revision=source.revision)
        keys = regex_keys(unit.text)             # #123, SHA, path, @handle
        cands = mapping(source.kind).to_candidates(unit) if source.tabular \
                else s1_extract(unit, schema_card)
        for c in cands:
            c.evidence = [Evidence(loc, c.quote)]
            c.links = [resolve_key(k) for k in keys]   # S0 join first
            c.valid_from = unit.timestamp or source.revision_time
            yield c                              # enters the S1-to-S2 loop
```

**Failure modes**

| Failure | Symptom | Detection | Mitigation |
|---|---|---|---|
| S1 hallucinated edge | Plausible, unsupported triple | Quote absent from cited span on re-read | Reject unless quote appears verbatim |
| Wrong entity merge | Two people/components fused | Key conflict; typicality outlier | Only exact-ID merges automatic; rest to review |
| Negation/status error | "Rejected" ADR stored as accepted | Gold status F1 | Front-matter first; S1 fallback flagged |
| Schema sprawl | Near-duplicate classes | Proposal queue growth; alias overlap | Embedding duplicate check; CQ regression |
| Derived view drift | Record and graph disagree | Count/checksum in `doctor` | Rebuild derived views from the record |
| Anchor drift | Citation no longer resolves | Provenance completeness < 100% | Revision + anchor + context hash |
| Gate latency | Ingest slows as graph grows | Per-candidate gate time | Delta validation only |
| VLM misreads diagram | Wrong edges | Gold spot-check | `kind=observation`, never auto-accepted |

---

## 6. Evaluation harness

**Gold set** (labelled blind; pre-filling labels with the same model inflates scores). A real OSS repo with a freezable export, plus Owler itself.

| Slice | Size | "Correct" means |
|---|---|---|
| Issues/PRs | 50 | Type, linked entities, relations (`fixes`, `duplicateOf`) match labels |
| ADRs | 20 | Status, supersedes, affected component match |
| Transcripts | 10 short segments | Decisions/action items extracted with correct timestamp and owner |
| CI logs | 15 | Failure class and the commit/PR it points to |
| Screenshots/diagrams | 10 | Faithful caption; component-box recall (edges not scored) |
| Competency questions | 25 | Query returns the gold set with citations |

Labelling effort is about 1.5 days.

**Metrics.**
- Provenance completeness = accepted assertions with verified locator and quote / accepted. Threshold 100%.
- SHACL pass rate = conforming accepted / accepted. 100%. Violations per 1k = violations / (assertions/1000): hard 0, soft <= 5.
- Extraction precision = correct / emitted; recall = correct / gold. P >= 0.85, R >= 0.60.
- S1 typicality accuracy = top-1 class correct / items >= 0.80. Alignment recall@3 >= 0.90.
- CQ coverage = correct / 25 >= 20.
- Query latency p95 < 500 ms (structured), < 10 s (NL-to-query). Gate time per candidate tracked (threshold set after Phase 1).
- Ingest throughput tracked, no threshold.

**Smoke test.** `owler smoke` ingests a frozen mini-fixture (20 issues, 2 ADRs, 1 transcript, 1 screenshot) with recorded S1 responses by default, live model with `--live`. Runs the gate, evaluates 5 CQs, checks the thresholds, exits non-zero on any failure. Target under 3 minutes, offline.

---

## 7. Open questions and quarantine

| Open question | Cheapest experiment (<= 1 day) |
|---|---|
| Which local model size and runtime? | 50 gold issues x 3 models; compare P/R and docs/min |
| Typicality estimator: centroid+radius vs k-NN density vs SVDD? | Top-1 accuracy and outlier false-positive rate on the 50 issues |
| Is OWL-RL worth keeping? | List CQs needing inference; if none, delete |
| Does the chosen graph engine hold at repo scale? | 500k synthetic quads, 10 CQs, p95 |
| Is any S1 confidence usable? | Reliability plot of `s1_rank` vs gold; choose `T` |
| Can a VLM recover diagram components? | 10 screenshots, component recall |
| ASR + speaker attribution reliability? | 5 clips, decision and owner extraction |
| Delta definition: how large a neighbourhood must the gate see? | Seed 20 known cross-entity violations; check the gate catches them |

**Quarantine.**
- All unsourced numbers (F, G, H savings figures; "zero discard rate").
- Unverified names: EvoOntology, Large Ontology Models, ontology-as-kernel, Neo4j Ontology Graph Spec, the "178-paper survey", the "Oct 2026 EMNLP" claim, BIKG/Skywise as production proof.
- Self-reported LLM confidence read as probability.
- Conceptual Spaces quality dimensions; autonomous schema commits; "Semantic Firewall".
- Any cloud-model tier in the offline path.

None of these were opened and disproven; they are unverified.
