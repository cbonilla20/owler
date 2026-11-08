# ADR-21: Use an HNSW Search index for entity similarity

Status: Accepted

## Context
Issue #33 measured 4 seconds per search on a store with 600k entities. The linear scan chosen in ADR-18 does not scale.

## Decision
ADR-18 is replaced by this decision. We build an HNSW Search index with the DuckDB vss extension. This decision affects the Query engine and the Search index. The Search index lives inside the Storage layer and is rebuilt from it on startup. The Query engine now asks the Search index for every similarity lookup.

## Consequences
BM25 full-text search was discussed but is not part of this decision; the Query engine does not depend on a Full-text index yet.
