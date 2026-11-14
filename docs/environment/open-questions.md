# Owler: environment and runtime questions still open

Unresolved items about one machine, server or model build: which model to run in each role, thresholds tuned to a model build, memory. Owler's product questions are in `../open-questions.md`; decided runtime items are in `decisions.md` in this folder. Moved here from `../open-questions.md` on 2026-11-13.

| Item | State | Next step |
|---|---|---|
| Real memory use of the stack | **Measured (decision 41), categorizer halved (decision 51).** `scripts/measure_memory.py` during `demo --live`: oMLX 9.0 GB peak. The Owler process (categorizer) went from 13.3 GB peak in float32 to 6.5 GB with the 4-bit MLX conversion | Re-measure the whole stack with Qwen as S1 extractor (about 21 GB in oMLX) + the MLX categorizer |
| In-process MLX engine (no oMLX) | Rejected for now (decision 2) | Add as a new engine `kind` only if oMLX becomes a problem |
| Extractor for real prose | Per-source predicate lists raised Nemotron's yield on real design docs from about 0.1 to 1.6 candidates per chunk. Labelled samples (40 accepted facts each, same 4 docs, diagrams parsed): precision Nemotron 0.53, Qwen3.6-35B 0.75 (+-15 points), Qwen 2.4x slower. Common errors: document sections or tables taken as components, reversed direction, `informs` on non-concepts. **Memory unblocked (decisions 51-53):** run phased (`scripts/phased-ingest.sh`), Qwen and the categorizer never share memory; golden set with Qwen: precision 0.981, recall 0.810, wired peak 25 GB | Measure Qwen on the frozen real-data set (roadmap step 2) through the phased script; if it beats Nemotron there, re-record the golden set with Qwen and switch if every floor passes. Judge further extractor changes on a fixed labelled real-data set, not on new samples |
