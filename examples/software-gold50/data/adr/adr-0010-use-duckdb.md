# ADR-10: Use DuckDB and Parquet for the Storage layer

Status: Accepted

## Context
ADR-7 chose SQLite, but SQLite cannot scan columnar data efficiently. Analysts also asked for files they can open outside the tool. The Storage layer needs vector search and a portable snapshot format.

## Decision
We will use DuckDB for the Storage layer. This decision supersedes ADR-7. The Parquet exporter depends on the Storage layer. The Embedding service requires the Storage layer to keep its vectors.

## Alternatives considered
We considered Postgres with pgvector, which was already left behind in ADR-3. We did not choose LanceDB.

## Consequences
The Query engine relies on the Storage layer for every read. Only one process may write at a time.
