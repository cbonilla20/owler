# ADR-24: Serialise writes with a single Write lock

Status: Accepted

## Context
DuckDB allows one writer per file (see ADR-10). Issue #45 reported a corrupted proposals file after two ingest runs overlapped.

## Decision
All writers take the Write lock before they touch the Storage layer. This decision affects the Storage layer and the Ingestion service. The Ingestion service depends on the Write lock, and so does the Review queue when a reviewer accepts an item.

## Consequences
The MCP server opens the database read-only and does not need the Write lock. A second ingest run waits instead of failing.
