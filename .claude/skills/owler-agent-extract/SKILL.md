---
name: owler-agent-extract
description: Run Owler's S1 extraction or schema discovery with Claude Code subagents (Haiku) as the model, through the `agent` engine kind (decision 74). Use when the models profile binds s1_extractor or s1_discoverer to an engine of kind `agent`, when `owler ingest` fails with AgentAnswerMissing, or when the user asks to ingest/discover "with Haiku" or "with the agent".
---

# Owler extraction by Claude Code subagents

Owler writes the prompts, subagents answer them, Owler checks and replays the answers. The pipeline (quote
grounding, modality, gate, categorizer if configured) is the same as with a local model.

## Headless first (decision 78)

If the engine in the models profile has a `harness` (e.g. `harness: {name: claude-code}`), there is nothing to do
here: `owler ingest` (and `ingest --discover`) answers the missing prompts itself with one headless call per batch
and reports tokens and cost under `agent`. Run the ingest with Bash (in the background for a large corpus) and read
only its summary. A failed batch stops the ingest with exit 2; rerun it and only the missing prompts are asked.
The documents go to the harness's provider on every such ingest: for material that is not the user's own (client
repos, work projects), confirm first. The steps below are the manual path, for an engine without a harness (Claude
Code subagents answer the batches).

## Before you start

- The models profile must bind the role to an `agent` engine (`profiles/claude-agent.yaml`, or `haiku_agent` in
  `profiles/m4-omlx.yaml`). `uv run owler doctor` shows `llm_chat: ... is a coding agent`.
- **The documents go to Anthropic.** For anything that is not the user's own public or personal material (client
  repos, work projects), confirm with the user before step 2.
- Use the same `--home`, `--domain`, `--kind`, `--glob` and `--discover` in every step: they decide the prompts.

## Steps

1. Write the prompts (reads the store, never writes it):
   ```bash
   uv run owler --home H --domain D agent prompts PATH --kind K [--glob '*.md'] [--discover] --out BATCHES [--batch 15]
   ```
   It prints `prompts` and `batches`. 0 prompts: everything is answered; go to step 4.
2. Answer each batch with one subagent: `Agent` tool, `model: "haiku"`, `subagent_type: "general-purpose"`, prompt =
   the text of `BATCHES/TASK.md` below the `---` line with `{batch}` and `{answers}` replaced by the absolute paths of
   `batch-NNN.json` and `answers-NNN.json`. At most 20 subagents run at once: launch in waves of up to 20 in one
   message, then the next wave as they finish. Do not read the batches yourself and do not give subagents any other
   file (labels, answer keys, other runs): they answer from the batch only. For several hundred batches, ask the user
   whether to use a workflow instead of waves.
3. Load the answers:
   ```bash
   uv run owler --home H --domain D agent answers BATCHES
   ```
   Exit 2 means some answers are missing or invalid (`missing_batches`, `invalid_keys`): rerun those batches (delete
   the bad `answers-NNN.json` first) and repeat step 3. `quotes_not_in_text` counts quotes that quote grounding will
   refuse; a high number means a subagent paraphrased.
4. Ingest as usual; every S1 answer is now a cache hit (`llm_calls: 0`):
   ```bash
   uv run owler --home H --domain D ingest PATH --kind K [--glob ...] [--discover] [--report REPORT.md]
   ```

## Notes

- Answers are cached under the engine's `model` name (e.g. `claude-haiku-5-5`); a different model name, schema edit
  or prompt change asks again for the affected prompts only.
- A batch answered by one subagent is not the same as independent calls, and two runs differ. The cache is the record:
  `owler cache export` keeps it for replay.
