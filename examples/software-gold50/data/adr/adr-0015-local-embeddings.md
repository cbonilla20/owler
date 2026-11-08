# ADR-15: Run embeddinggemma locally for the Embedding service

Status: Accepted

## Context
The first prototype of the Embedding service called a hosted embeddings API. That needed network access and a paid key, and issue #17 showed how fragile model loading was on startup.

## Decision
We will run embeddinggemma locally through oMLX. This decision affects the Embedding service. The Embedding service depends on the Model gateway to reach oMLX. The Ingestion service waits for the Embedding service before it stores a new entity.

## Consequences
If we ever moved back to a hosted embeddings API, the Embedding service would depend on an Auth proxy. The Search index does not depend on the Model gateway; it only reads vectors that are already stored.
