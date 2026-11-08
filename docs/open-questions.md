# Owler: what is still open

Only unresolved items. Anything decided lives in `decisions.md`. Last reviewed 2026-11-08.

| Item | State | Next step |
|---|---|---|
| Typicality estimator for S1 (centroid vs k-NN vs SVDD) | Not built. The categorizer yes/no check replaced the need so far | Build only if real data shows off-topic items passing the support check |
| Delta neighbourhood for the gate | 1-hop is implemented. Cross-entity rules (uniqueness, counts) are not checked globally | Add a scheduled full pass; test with 20 known violations |
| Real memory use of the stack | Unmeasured. oMLX RSS undercounts MLX weights | Measure with Activity Monitor / `vm_stat` during `demo --live` |
| Media (audio, images, PDFs) | Not built. oMLX serves `Qwen3-VL-4B`, `MarkItDown`, `OmniVoice` | Decide after the text path works on real data |
| Search at scale | Brute-force cosine and keyword match | Try DuckDB `vss` (HNSW) and `fts` (BM25) when a store passes ~50k chunks |
| Distribution (solo -> many) | Rules adopted: ULID ids, namespaces, idempotent ingest, OpenAI-compatible endpoints. Nothing built | Parquet on object storage first; DuckDB allows one writer |
| Mapper sandboxing | Mappers run unsandboxed | Needed before accepting mappers from anyone but the user |
| Authorization policy (who may accept what) | `review.allow()` hook exists and always allows | Add a real policy when more than one reviewer exists |
| In-process MLX engine (no oMLX) | Rejected for now (decision 2) | Add as a new engine `kind` only if oMLX becomes a problem |
| Open code-review findings | See `reviews/2026-11-08-code-review.md` | Status is tracked in that file |
