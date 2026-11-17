# Docs index

| File | Status | What it is |
|---|---|---|
| `decisions.md` | **current** | Every decision about Owler itself (engine, schema, gate, review, tools), with reasons and measured results. The source of truth |
| `open-questions.md` | **current** | What is still unresolved about Owler itself |
| `environment/` | **current** | Runtime decisions and open questions tied to one machine and model build: inference server, which model fills each role, benchmarks, memory. Same numbering as `decisions.md` |
| `roadmap.md` | **current** | Next steps in order (with status) and the usage scenarios Owler must serve |
| `adjudication.md` | rationale | Why the ontology design looks the way it does (council judgement). Sections 1, 2, 4-6 still hold |
| `mcp-testing.md` | current | How to register the MCP server in Claude Code and what to expect |
| `design-patterns-review.md` | current | Verdicts on the design-pattern ideas; adopted ones are decisions 22-24 |
| `explainer/` | current | Technical explainer: page (`owler.html`), STE text, decisions and objections, diagram sources. Rebuild: `python3 docs/explainer/diagrams/make_diagrams.py && python3 docs/explainer/build_page.py` |
| `versioning.md` | current | SemVer policy, the public contracts it covers, release steps. The changelog is `../CHANGELOG.md` |
| `references.md` | current | Standards, papers and systems tied to decisions, each checked on 2026-11-08 (status per row) |
| `reviews/` | local only | Code reviews and retrospectives; kept on the owner's machine, not in the repository (gitignored since 0.6.0) |
| `archive/` | local only, **not current** | Superseded discussions and raw council output; not in the repository (gitignored since 0.6.0). Links to it in older docs point at the owner's copy |

Rule: when a document stops describing the system, move it to `archive/` with a banner or delete it.
