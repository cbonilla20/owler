# Question battery baseline (decision 99, 2026-11-16)

`questions.yaml` asked to Claude Haiku 5.5 through `claude -p`, one call per question, once each:

- `with-owler.json`: only the Owler MCP tools (`--allowedTools=mcp__owler__*`) over a store built by `owler demo --offline`;
- `without-owler.json`: only Read, Grep and Glob over a copy of `data/` alone (no gold, no CQs in reach).

Re-score with `owler questions score <file>` on a store from `owler demo --offline`. Commands:

```bash
owler --home H questions run --with-owler --out with-owler.json \
  --cmd 'claude -p --output-format json --model claude-haiku-5-5 --mcp-config owler-mcp.json --strict-mcp-config --allowedTools=mcp__owler__* {prompt}'
cd copy-of-data-parent && owler --domain examples/software-gold50 questions run --without-owler --data ./data --out without-owler.json \
  --cmd 'claude -p --output-format json --model claude-haiku-5-5 --strict-mcp-config --allowedTools=Read,Grep,Glob {prompt}'
```

`--allowedTools` takes several values: use the `=` form, or it swallows the prompt.
