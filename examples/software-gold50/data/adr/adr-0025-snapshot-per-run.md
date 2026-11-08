# ADR-25: Export a snapshot at the end of every ingest run

Status: Accepted

## Context
Nightly snapshots were up to a day old, and analysts compared numbers from different days without noticing.

## Decision
Instead of the nightly job from ADR-19, the Parquet exporter now runs at the end of every ingest run. This decision affects the Parquet exporter and the Ingestion service. The Ingestion service now depends on the Parquet exporter to finish a run.

## Consequences
The Snapshot scheduler from ADR-19 is removed. We might bring it back for very large stores, where a full export after each run would take too long.
