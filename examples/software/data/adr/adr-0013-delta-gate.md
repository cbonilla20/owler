# ADR-13: Run the Gate on deltas only

Status: Accepted

## Context
Validating the whole graph on every insert is too slow once the store holds more than a few thousand assertions.

## Decision
The Gate validates the candidate and its neighbours only. This decision supersedes ADR-9. It also amends ADR-8 but does not replace it. The Ingestion service needs the Gate for every candidate.

## Consequences
Cross-entity rules are checked in a scheduled full pass.
