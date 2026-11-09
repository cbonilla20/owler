# Owler: what is still open

Only unresolved items. Anything decided lives in `decisions.md`. Last reviewed 2026-11-08.

| Item | State | Next step |
|---|---|---|
| Typicality estimator for S1 (centroid vs k-NN vs SVDD) | Not built. The categorizer yes/no check replaced the need so far | Build only if real data shows off-topic items passing the support check |
| Delta neighbourhood for the gate | **Partly closed (decision 39).** `owler check-graph` / `owler_check_graph` run the full SHACL pass; a test plants 20 violations and finds all 20. Nothing schedules it yet | Run it after merges, reviews and schema edits (cron, launchd or CI); SHACL-SPARQL rules for uniqueness across entities if a domain needs them |
| Real memory use of the stack | **Measured (decision 41)** with `scripts/measure_memory.py` (`footprint`, which counts GPU memory; RSS does not) during `demo --live`, 224 s: oMLX 9.0 GB peak (8.4 mean), Owler process 13.3 GB peak (8.5 mean), system wired 18.8 GB peak, compressor up to 8.8 GB on a 36 GB machine. The categorizer loads in float32 (no `dtype` in `categorizer.py`) | Try `torch_dtype=bfloat16`/`float16` for the categorizer and re-measure memory, AUC and run-to-run identity (decision 27) before adopting |
| Media (audio, images, PDFs) | Not built. oMLX serves `Qwen3-VL-4B`, `MarkItDown`, `OmniVoice` | Decide after the text path works on real data |
| Search at scale | Brute-force cosine and keyword match | Try DuckDB `vss` (HNSW) and `fts` (BM25) when a store passes ~50k chunks |
| Distribution (solo -> many) | Rules adopted: ULID ids, namespaces, idempotent ingest, OpenAI-compatible endpoints. Nothing built | Parquet on object storage first; DuckDB allows one writer |
| Mapper sandboxing | Mappers run unsandboxed | Needed before accepting mappers from anyone but the user |
| Authorization policy (who may accept what) | `review.allow()` hook exists and always allows | Add a real policy when more than one reviewer exists |
| In-process MLX engine (no oMLX) | Rejected for now (decision 2) | Add as a new engine `kind` only if oMLX becomes a problem |
| Rejected alternatives and accepted trade-offs as facts | **Measured, not adopted (decision 40).** `rejectsAlternative` in the main S1 prompt finds 5/8 rejections with no false positive, but costs 3 existing facts and 2 CQs. Patch, gold rows and numbers in `examples/software-gold50/experiments/`. `hasConsequence` (literal) not tried: the evaluator matches literal objects exactly, so it needs a quote-based matcher first | Separate S1 pass for this predicate only; re-measure with the patch |
| Open code-review findings | See `reviews/2026-11-08-code-review.md` | Status is tracked in that file |
| `partOf` in the software schema | **Partly closed (decisions 45-47).** `partOf` ships in the core schema; `examples/software-gold50` extends core, but its ADRs do not expose `partOf` (their prose rarely states containment). Discovery on real design docs ranked 'part of' first | Expose `partOf` on design-doc sources of real projects and measure; add gold rows if a doc source joins the gold set |
| Merge-proposal threshold for code-like names | Same trial: all 50 merge proposals (similarity 0.81-0.95) were different things with similar short names (`IBKR sync routes` ~ `IBKR routes`, `DrawdownChart.tsx` ~ `PerformanceChart.tsx`). `thresholds.merge_propose` is 0.80 for every class | Make the threshold per class in `schema.yaml` (e.g. no embedding merges for file-like or code-like names); measure on the gold set's merge decisions |
| Changelog entries | Same trial: 29 refused candidates invented issue or ADR numbers for changelog and doc lines ("X no longer fails"). The schema has no place for a change that is not an issue | A `Release`/`Change` class keyed by version with a `changes` predicate, from an S0 changelog mapper (Keep a Changelog headings), not S1 |
| Low S1 yield on real prose | About 0.1 candidates per chunk on real design docs (strict and discovery runs), against several per ADR chunk on the gold set | Try a larger extractor on the same chunks (role swap in `models.yaml`), and S0 mappers for structured parts (Mermaid diagrams, folder trees) |
