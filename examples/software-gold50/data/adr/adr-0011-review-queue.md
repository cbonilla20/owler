# ADR-11: Add a review queue for schema proposals

Status: Proposed

## Decision
Unknown predicates and classes go to the Review queue instead of the schema. Reviewers use the MCP server and the CLI to accept or reject items. This decision affects the Review queue and the Gate.

## Notes
The Review queue does not depend on the Query engine. It depends on the Storage layer.
