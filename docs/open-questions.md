# Owler: what is still open

Only unresolved items. Anything decided lives in `decisions.md`. Last reviewed 2026-11-08.

| Item | State | Next step |
|---|---|---|
| Typicality estimator for S1 (centroid vs k-NN vs SVDD) | Not built. The categorizer yes/no check replaced the need so far | Build only if real data shows off-topic items passing the support check |
| Delta neighbourhood for the gate | **Partly closed (decision 39).** `owler check-graph` / `owler_check_graph` run the full SHACL pass; a test plants 20 violations and finds all 20. Nothing schedules it yet | Run it after merges, reviews and schema edits (cron, launchd or CI); SHACL-SPARQL rules for uniqueness across entities if a domain needs them |
| Real memory use of the stack | Unmeasured. oMLX RSS undercounts MLX weights | Measure with Activity Monitor / `vm_stat` during `demo --live` |
| Media (audio, images, PDFs) | Not built. oMLX serves `Qwen3-VL-4B`, `MarkItDown`, `OmniVoice` | Decide after the text path works on real data |
| Search at scale | Brute-force cosine and keyword match | Try DuckDB `vss` (HNSW) and `fts` (BM25) when a store passes ~50k chunks |
| Distribution (solo -> many) | Rules adopted: ULID ids, namespaces, idempotent ingest, OpenAI-compatible endpoints. Nothing built | Parquet on object storage first; DuckDB allows one writer |
| Mapper sandboxing | Mappers run unsandboxed | Needed before accepting mappers from anyone but the user |
| Authorization policy (who may accept what) | `review.allow()` hook exists and always allows | Add a real policy when more than one reviewer exists |
| In-process MLX engine (no oMLX) | Rejected for now (decision 2) | Add as a new engine `kind` only if oMLX becomes a problem |
| Rejected alternatives and accepted trade-offs as facts | Proposed, not built. `owler_lineage` / `scope=document` already return the text; the graph has no `rejectsAlternative` (Decision → Component) or `hasConsequence` (Decision → literal) predicate, so SPARQL cannot ask "what did we reject?". Needs `s1: true` predicates in `examples/software/schema.yaml`, an S1 re-run (the schema card changes, so the recorded `s1_cache.jsonl` misses), new gold rows, and a check that "We did not choose LanceDB" survives the gate. The gate drops `negated` modality today | Run with oMLX when the main benchmark session is idle; accept only if precision on the new predicates matches the existing floor |
| Open code-review findings | See `reviews/2026-11-08-code-review.md` | Status is tracked in that file |
