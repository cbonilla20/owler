# ADR-17: Record and replay model answers

Status: Accepted

## Context
Tests that call a live model are slow and are not repeatable. A benchmark run on one machine could not be reproduced on another.

## Decision
Every S1 answer and every categorizer decision is stored in the Response cache, keyed by model, prompt and output schema. This decision affects the Response cache, the S1 extractor and the Categorizer. The Response cache keeps its rows in the Storage layer, so it cannot work without it. The Smoke test relies on the Response cache to run without a model server.

## Alternatives considered
We could have mocked the Model gateway instead. In that case the Smoke test would have depended on a Mock server, and the mocks would drift from real answers.
