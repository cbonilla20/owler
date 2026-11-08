# ADR-12: Serve the MCP server over HTTP with API keys

Status: Rejected

## Context
Issue #11 asked whether the MCP server can run over HTTP so that remote agents can call it.

## Decision
We rejected the HTTP transport for now. This decision affects the MCP server, which stays on stdio. An Auth proxy would have depended on the MCP server, but it will not be built.
