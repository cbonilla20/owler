# ADR-3: Use PostgreSQL for storage

Status: Superseded

## Context
The first prototype stored assertions in PostgreSQL. The Storage layer needed a server process, which made offline use hard.

## Decision
We used PostgreSQL for the Storage layer.
