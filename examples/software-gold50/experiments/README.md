# Experiments on the golden dataset

Changes that were measured but not adopted. Each one is a patch against the default domain, so it can be re-run
when the model, the prompt or the dataset changes.

## `rejects-alternative.patch` (decision 40, 2026-11-08) — adopted in its own S1 pass by decision 97

The gold facts and the predicate are now part of the default domain; the patch is kept as the record of the
main-prompt experiment below and no longer applies.

Adds the class `Alternative` and the S1 predicate `rejectsAlternative` (Decision -> Alternative) to `schema.yaml`,
plus 8 gold facts with quotes. The predicate description tells the model that a stated rejection is factual for
this predicate, and that it must name the option as the text does.

**Re-run** (needs oMLX and the categorizer; about 3 minutes; restore the cache afterwards):

```bash
git apply examples/software-gold50/experiments/rejects-alternative.patch
uv run owler --json smoke --domain examples/software-gold50 --record
uv run owler --json smoke --domain examples/software-gold50 --keep     # then: check_gold.py --home <kept dir>
git checkout examples/software-gold50                                   # back to the default domain and cache
```

**Result with Nemotron-3.5-Bolt-E4B** (extraction is deterministic: the old prompt re-recorded gives identical numbers):

| | default (63 gold) | + predicate, extra clause in the generic prompt | + predicate, description only |
|---|---|---|---|
| Old predicates found | 53/63 | 49/63 | 50/63 |
| `rejectsAlternative` found | n/a | 2/8 | 5/8 |
| S1 precision | 0.964 | 0.909 | 0.982 |
| Categorizer AUC | 0.906 | 0.738 | 0.936 |
| CQ coverage | 0.84 | 0.76 (cq14, cq15 lost) | 0.76 (cq14, cq15 lost) |

Found: LanceDB (ADR-10), pushing snapshots to S3 (ADR-19), HTTP transport (ADR-12), cuantización a 4 bits (ADR-22),
entry points (ADR-23). Missed: Postgres with pgvector (proposed as `supersedes`), mocking the Model gateway (labelled
hypothetical), BM25 full-text search.

**Why not adopted:** the new predicate is precise, but it costs 3 facts on the existing predicates and two
competency questions, and fails the recall and CQ floors. One loss is systematic, not noise: "Instead of the nightly
job from ADR-19" stopped producing `ADR-25 supersedes ADR-19`, because "instead" now reads as a rejection.

**Gold lesson:** the first gold pass searched English words only and missed 4 of the 8 rejections (one is in
Spanish). The live audit found them; they were added before the second run, with labels that follow the predicate
rule.

**Next attempt:** a second, separate S1 pass that only asks for `rejectsAlternative`, so the main prompt is unchanged.
