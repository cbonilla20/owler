# ADR-19: Publish nightly Parquet snapshots

Status: Superseded

## Context
Analysts asked in #13 for files they can open outside the tool. ADR-10 made Parquet the portable format.

## Decision
A Snapshot scheduler runs the Parquet exporter every night at 02:00. This decision affects the Parquet exporter and introduces the Snapshot scheduler. The Snapshot scheduler needs the Parquet exporter and the Storage layer.

## Alternatives considered
We considered pushing snapshots to S3. We did not adopt it, so the Snapshot scheduler does not depend on an Object store.
