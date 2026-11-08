# ADR-14: Add a Mapper registry

Status: Accepted

## Decision
We will add a Mapper registry so each namespace can load its own mappers. The Mapper registry depends on the storage layer. This decision affects the Ingestion Service.

## Consequences
The CLI depends on the Mapper registry to list the available mappers.
