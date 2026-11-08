# ADR-16: Route model calls through a Model gateway

Status: Accepted

## Context
Each part of the system had its own HTTP client and its own idea of which model to call. Changing the generator meant editing three files.

## Decision
We add a Model gateway that maps roles such as s1_extractor and embedder to engines listed in models.yaml. This decision affects the Model gateway and the S1 extractor. The S1 extractor depends on the Model gateway for every chat call. The CLI also depends on the Model gateway, because the doctor command asks it which engine serves each role.

This amends ADR-15 but does not supersede it.

## Notes
The Categorizer runs in-process and does not depend on the Model gateway.
