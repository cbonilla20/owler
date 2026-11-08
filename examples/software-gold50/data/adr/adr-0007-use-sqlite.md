# ADR-7: Use SQLite as the system of record

Status: Accepted

## Context
ADR-3 required a database server, which blocks offline work on a laptop. The Storage layer must run in a single process.

## Decision
We will use SQLite for the Storage layer. This decision supersedes ADR-3. The Ingestion service depends on the Storage layer.

## Consequences
The Gate must validate candidates before they reach the Storage layer.
