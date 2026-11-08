# ADR-23: Load mappers from Python entry points

Status: Rejected

## Context
Issue #18 asked for per-team mappers, and ADR-14 answered it with the Mapper registry. Some teams then asked to ship their mappers as pip packages.

## Decision
We rejected entry points. This decision affects the Mapper registry. Had it been accepted, it would have superseded ADR-14.

The Mapper registry keeps reading mappers.py from each domain directory, and the Mapper registry does not depend on the Package index. The Ingestion service calls the Mapper registry for each source kind.
