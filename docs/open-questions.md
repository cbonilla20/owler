# Owler: what is still open

Only unresolved items about Owler itself. Anything decided lives in `decisions.md`. Last reviewed 2026-11-13: items closed by decisions 55-60 were removed (merge threshold for code-like names: 55; changelog entries: 56; arrow meaning: 57; co-listed names: 58; scheduling `check-graph`: 59); review findings are tracked in `reviews/`. Questions about one machine or model build (which extractor, memory, thresholds for a model build) are in `environment/open-questions.md`. Last reviewed 2026-11-12.

| Item | State | Next step |
|---|---|---|
| Typicality estimator for S1 (centroid vs k-NN vs SVDD) | Not built. The categorizer yes/no check replaced the need so far | Build only if real data shows off-topic items passing the support check |
| Delta neighbourhood for the gate | **Closed for the software domain (decisions 39, 59).** `owler check-graph` runs the full SHACL pass, and `--if-needed` makes it cheap to schedule (README) | SHACL-SPARQL rules for uniqueness across entities if a domain needs them |
| Media: what is left after decision 111 | PDFs, Office files, email, HTML, subtitles, OCR and audio are rendered to text (decision 111). Not built: tables inside PDFs, bounding boxes, diagrams and charts that exist only as pictures, email attachments as their own sources, video frames | Tier 2 (a vision model describing a picture) only behind review, like discovery; PDF tables with a ruling-line parser when a real corpus needs them |
| Search at scale | Brute-force cosine and keyword match | Try DuckDB `vss` (HNSW) and `fts` (BM25) when a store passes ~50k chunks |
| Distribution (solo -> many) | Rules adopted: ULID ids, namespaces, idempotent ingest, OpenAI-compatible endpoints. Nothing built | Parquet on object storage first; DuckDB allows one writer |
| Mapper sandboxing | Mappers run unsandboxed | Needed before accepting mappers from anyone but the user |
| Authorization policy (who may accept what) | `review.allow()` hook exists and always allows | Add a real policy when more than one reviewer exists |
| Rejected alternatives and accepted trade-offs as facts | **Measured, not adopted (decision 40).** `rejectsAlternative` in the main S1 prompt finds 5/8 rejections with no false positive, but costs 3 existing facts and 2 CQs. Patch, gold rows and numbers in `examples/software-gold50/experiments/`. `hasConsequence` (literal) not tried: the evaluator matches literal objects exactly, so it needs a quote-based matcher first | Separate S1 pass for this predicate only; re-measure with the patch |
| `partOf` in the software schema | **Partly closed (decisions 45-47).** `partOf` ships in the core schema; `examples/software-gold50` extends core, but its ADRs do not expose `partOf` (their prose rarely states containment). Discovery on real design docs ranked 'part of' first | Expose `partOf` on design-doc sources of real projects and measure; add gold rows if a doc source joins the gold set |
