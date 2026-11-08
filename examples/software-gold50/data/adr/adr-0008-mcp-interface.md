# ADR-8: Expose the ontology through an MCP server

Status: Accepted

## Decision
The MCP server exposes search and evidence tools to coding agents. The MCP server depends on the Query engine.

## Consequences
The CLI depends on the Query engine as well, so both interfaces answer the same way.
