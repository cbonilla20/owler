# ADR-18: Use brute-force cosine search for entities

Status: Superseded

## Context
Entity resolution and the search command need nearest neighbours over entity embeddings. The store holds a few thousand entities.

## Decision
The Query engine computes cosine similarity against every entity embedding. This decision affects the Query engine. The Query engine depends on the Embedding service to embed the query text.

## Consequences
Search is linear in the number of entities. That is fine for thousands of rows, not for millions.
