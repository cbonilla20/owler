# software-gold50: a larger gold set for the software domain

The default domain for demo, smoke, tests and evaluation. It grew out of an original, smaller fixture set of the
same fictional project (`examples/software/`: 8 S1 gold facts, 19 CQs, 5 vs 8 categorizer samples), too small to
trust (see `docs/archive/open-decisions-first-draft.md`, D-4 and D-10). That set was removed on 2026-11-13 (review
2026-11-13, T5; it is in git history): its issues #1-#26, commits and ADRs live on here unchanged.

## What is in it

| File | Content |
|---|---|
| `schema.yaml`, `mappers.py` | the software schema (extends `core`, decision 45) and its S0 mappers |
| `data/issues.json` | 70 tracker records: **54 issues** + 16 pull requests. #1-#26 are the original fixtures (unchanged); #27-#70 are new |
| `data/git_log.txt` | **27 commits** (13 original + 14 new), `\x1e`/`\x1f` format as `ingest-git` writes it |
| `data/adr/*.md` | **20 ADRs**: the 9 originals (ADR-3, 7-14, unchanged) + 11 new (ADR-15 to ADR-25) |
| `gold.yaml` | gold facts in the format `evaluate.py` reads (`s0`, `s1`, `triage`, `thresholds`) |
| `s1_evidence.yaml` | the verbatim quote, source ADR and an explicit/implicit flag for every S1 gold fact |
| `negatives.yaml` | statements that look like facts but must NOT be accepted (format is described in the file header) |
| `cqs.yaml` | 25 competency questions (format read by `query.run_cqs`) |
| `check_gold.py` | offline consistency checks, and an audit of a store built live from this domain |

`s1_cache.jsonl` holds recorded model answers and `recorded-with.yaml` the profile they were recorded with. They make
`pytest`, `smoke` and `demo --offline` run with no server. Any change to `schema.yaml`, the prompt or the model makes
them miss: re-record from a live run (see below and AGENT.md).

### What the new data covers
- **Issues**: bugs, features and questions. Some are terse one-liners (#38 "crash", #61, #68, #69 with an empty body).
  Some are long and rambling (#43). Some are Spanish or mixed Spanish/English (#29, #35, #51, #66). There are
  duplicates (#39 -> #6, #53 -> #12). #57 is a discussion that contains hypothetical and negated prose ("If we moved
  to Postgres, ...", "we did NOT adopt Postgres in ADR-10").
- **PRs and commits**: closing keywords (`Fixes`, `Closes`, `Resolves`), and one commit that closes two issues
  (fc5d504 -> #59 and #38). There are also near-misses: `Refs #31`, `Towards #43`, "Also clarifies the review flow
  from #20", the Spanish "Relacionado con #49, pero no lo cierra", and the negated "This does not fix #31".
  Handles vary in case (`Dave`/`dave`, `Erin`/`erin`).
- **ADRs**: supersession stated explicitly ("supersedes ADR-7"), passively ("ADR-18 is replaced by this decision")
  and implicitly ("Instead of the nightly job from ADR-19, ..."). Three statuses are new to the set: Superseded
  (ADR-18, ADR-19), Proposed (ADR-20) and Rejected (ADR-23).
  - `dependsOn` is written in many ways: "depends on", "needs", "relies on", "requires", "waits for", "calls",
    "asks ... for", "lives inside", "so does the Review queue" (ellipsis), and in Spanish ("depende del").
  - Negated, hypothetical and counterfactual decoys: "does not supersede", "would depend", "Had it been accepted, it
    would have superseded ADR-14", "Si la hubiéramos adoptado, el Categorizer dependería del Model gateway".
  - ADR-22 is entirely in Spanish.
- **New components**: Model gateway, S1 extractor, Response cache, Smoke test, Categorizer, Search index, Snapshot
  scheduler, Auth proxy, Token store, Write lock. Components that appear only in negatives: Object store, Mock
  server, Package index, Full-text index, LanceDB.

## Counts

| Item | Count |
|---|---|
| Issues / PRs / commits / ADRs | 54 / 16 / 27 / 20 |
| **S0 gold facts** | **324**: authoredBy 97, state 70, label 58, title 47 (commits + ADRs), fixes 32, status 20 |
| **S1 gold facts** | **63** (24 original + 39 from the new ADRs): affects 31, dependsOn 27, supersedes 5 |
| S1 explicit / implicit | 39 / 24 (affects 23/8, dependsOn 13/14, supersedes 3/2) |
| **Triage labels** | **54** (every issue): bug 25, feature 17, question 12 |
| **Negatives** | **29**. S1: 20 (negated 10, counterfactual 4, hypothetical 3, decoy 3). S0: 9 (decoy 7, negated 2) |
| **Competency questions** | **25**. By predicate: title 2, state 4, authoredBy 2, label 1, issueType 1, fixes 4, status 2, supersedes 4, affects 3, dependsOn 5. Some CQs use more than one predicate |

`explicit: true` means the sentence uses the predicate's own wording. `explicit: false` covers coreference
("It depends on ..."), paraphrase ("needs", "is replaced by") and topic sentences ("We will use DuckDB for the
Storage layer" -> affects).

## Gold format notes
- `gold.yaml` `s0`/`s1` items must be 3-item lists: `evaluate.py` unpacks `for s, p, o in ...`. There is no room for
  a quote, so the quotes are in `s1_evidence.yaml`, in the same order. `check_gold.py` asserts that the two lists
  match.
- `negatives.yaml` is not read by the engine. A negative that is accepted only shows up as a lower `s1_precision`.
  `check_gold.py --home` reports negatives one by one.
- `thresholds` only holds the deterministic floors: provenance 1.0, required fields 1.0 and S0 recall 1.0.
  Model-dependent floors (S1 precision/recall, CQ coverage, AUC, triage) are left out on purpose. Add them after the
  first live run has been measured.
- CQs match component names case-insensitively, with `FILTER(LCASE(STR(?l)) = "...")`. The stored `rdfs:label` is
  whatever surface form the extractor wrote first ("Ingestion Service" vs "Ingestion service"). The original CQs
  match exact labels.

## Verify offline (no model server)

```bash
uv run python examples/software-gold50/check_gold.py
```

The script runs four checks:
1. All YAML files parse, and the gold conforms to `schema.yaml` (domains, ranges, enums, S1 predicates).
2. Every quote (63 gold and 29 negatives) is verbatim inside exactly one chunk of its source. Chunks come from
   `owler.sources.chunk_blob`, the same function ingestion uses.
3. A **S0-only engine run** (hash embedder, S1 disabled, no categorizer). Result: S0 recall **1.0 (324/324)**.
   It also shows which S0 negatives the mappers emit.
4. An **oracle run**. S1 is replaced by the gold facts, plus the 17 non-factual negatives with their true modality.
   The categorizer is replaced by the gold triage. Result: S1 precision and recall 1.0, CQ 25/25, triage 1.0,
   provenance 1.0, and 17 negatives routed to proposals as `non_factual`. This proves the gold passes the gate and
   SHACL and that every CQ can be answered. It does not measure any model.

The LLM and embedding URLs point at a discard port, so an accidental model call fails instead of reaching oMLX.

In a separate leak test, every negative was fed in as `factual`. S1 precision fell to 0.787 and CQs cq15 and
cq21-cq24 failed, so the CQs do detect leaked negatives.

## Run it live (only when the model server is free)

This domain is the fallback when no `--domain`, saved domain or `OWLER_DOMAIN` is set, and `.env.example` sets it.
The commands below still pass `--domain` so they work with any `.env`.

```bash
D=examples/software-gold50
H=/tmp/owler-gold50-live              # never .owler/demo

# 1. build a fresh store with the live models (S1 extractor, embeddinggemma, Decision-2.0 categorizer)
uv run owler --home $H --domain $D demo          # store goes to $H/demo; prints the eval

# 2. inspect the results
uv run owler --home $H/demo --domain $D eval
uv run owler --home $H/demo --domain $D cq
uv run owler --home $H/demo --domain $D proposals --limit 500     # non_factual / low_support / gate quarantines
uv run python $D/check_gold.py --home $H/demo    # negatives accepted, S1 recall by predicate, missing gold facts

# 3. optional: record the answers so later runs can be offline
uv run owler --home $H/demo --domain $D cache export $D/s1_cache.jsonl
uv run owler --home /tmp/owler-gold50-offline --domain $D demo --offline    # then replays them
```

A replay only works for the model that was recorded (decision 25). Recording with another generator needs
`OWLER_LLM_MODEL=...` on both runs.

## Known gaps
- **The issues are not S1 sources.** In `schema.yaml` only `adr` has an `s1` predicate list. So the hypothetical and negated prose in issue bodies (#57, #35, #50) is never extracted. It only tests
  triage robustness. To test the modality filter on issues, the schema would need a change, which is out of scope.
- **Known S0 false positive.** `mappers.py` `CLOSING` has no negation check, so "This does not fix #31" (PR#32)
  becomes `PR#32 fixes #31`. This is listed in `negatives.yaml` with `mapper_emits: true`. No CQ depends on it.
  The mapper also reads only one issue per keyword, so "Fixes #40, #41" would miss #41. The data avoids that
  phrasing, so S0 recall stays meaningful.
- **Non-ASCII handle.** The `@josé-núñez` handle (an original fixture) does not match the Person `key_pattern`. S0
  keys are not checked against the pattern, so it is stored as is, and the gold includes it.
- **One annotator, closed world.** There is no inter-annotator agreement. These labels are debatable:
  - Triage: #57 (discussion, labelled feature) and #14 (security requirement, labelled feature).
  - `affects`: ADR-8 -> MCP server (from "exposes"), ADR-19 and ADR-25 -> Snapshot scheduler ("introduces",
    "is removed").
  - `dependsOn`: Review queue -> Write lock (from the ellipsis "and so does the Review queue").
- **Triage is still small for per-class claims.** There are 12 questions. With 54 items the D-4 cross-validation
  is possible, but the per-class error bars are wide.
- **`decoy` negatives are not scored separately** by the engine. They only lower `s1_precision` when they are
  accepted.
- **Live behaviour and timings are unmeasured**, because no model was called while this set was built.
