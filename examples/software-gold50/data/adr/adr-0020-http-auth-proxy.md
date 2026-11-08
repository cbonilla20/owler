# ADR-20: Serve the MCP server over HTTP behind an Auth proxy

Status: Proposed

## Context
ADR-12 rejected an HTTP transport because there was no authentication. Issue #14 asks for tokens on the SPARQL endpoint, and issue #11 asks for remote agents.

## Decision
Remote agents reach the MCP server through an Auth proxy that checks API tokens. This decision affects the MCP server and the Auth proxy. The Auth proxy needs the Token store to check each request.

If it is accepted, this proposal would supersede ADR-12. In that case the Auth proxy would depend on the MCP server being reachable on a local port.
