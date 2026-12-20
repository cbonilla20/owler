# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting on this repository
(**Security → Report a vulnerability**). You should get an answer within a week.

## What Owler does with your data

- **Documents may leave the machine.** With the `claude-agent` or `m4-omlx` profiles, prose is sent to Anthropic
  through Claude Code to be extracted. With `openai-compatible`, it goes to the server you configure. Decide this per
  project; local engines keep everything on the machine. `owler doctor` shows where each role points.
- **Credentials stay in the environment.** Database DSNs and bucket keys are read only from environment variables
  (or the AWS credential chain); a DSN or key written in `connections.yaml` is refused. Every connection opens
  read-only. A model key is sent only to loopback hosts unless `OWLER_ALLOW_REMOTE=1`.
- **Domain code runs unsandboxed.** A domain's `mappers.py` is Python that `owler ingest` executes. Review it like any
  dependency. Readers (`owler mcp`, queries) never load it.
- **Model code.** `owler categorizer setup` runs the model folder's Python only with `--trust-remote-code`.
- **Agents.** The MCP server is read-only unless started with `--allow-review`; `owler sql` accepts one `SELECT` and
  blocks file access; SPARQL `SERVICE` is refused. An audience view (`--visibility`) holds only the rows that audience
  may see.
