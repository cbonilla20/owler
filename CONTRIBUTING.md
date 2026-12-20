# Contributing to Owler

Thanks for your interest. Owler is maintained by one person, so small, focused pull requests with a clear reason are
the easiest to review. For anything larger than a fix, open an issue first and describe the problem.
Everyone who takes part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

```bash
git clone https://github.com/cbonilla20/owler.git && cd owler
uv sync                                    # core only: no torch, no mlx, no model server needed
git config core.hooksPath scripts/hooks    # ruff + offline tests before each commit
uv run owler smoke                         # the bundled golden domain, recorded answers, every check
```

## Before you open a pull request

```bash
uv run ruff check src tests scripts examples
uv run pytest -q                           # offline end-to-end tests on examples/software-gold50
uv run owler --json smoke                  # exit 2 if a metric falls below its floor in gold.yaml
```

CI runs the same lint and tests on Linux for each pull request. The pull request template lists the rest of the
checks below.

## Conventions

- **Decisions are written down.** A change of behaviour adds a numbered row to `docs/decisions.md` (what, and why,
  with the measurement behind it) and a user-facing line under `## [Unreleased]` in `CHANGELOG.md` that cites it.
- **Public contracts are versioned.** CLI flags, `--json` keys, exit codes, MCP tools, domain files, profiles and the
  store format follow `docs/versioning.md`. A breaking change is marked **Breaking:** in the changelog and says what
  to do.
- **Models are configuration.** Never put a machine path, URL or model name in `src/`; bind roles in a profile.
- **Tests are end-to-end** on the golden store (`tests/conftest.py`). Parsers and filters may be tested as functions.
- **Recorded answers.** A change to a prompt, the schema card or `examples/software-gold50/schema.yaml` makes
  `s1_cache.jsonl` miss. Re-record with `owler smoke --record` (needs a live extractor) and say so in the pull request.
- **No real data in the repository.** Trials on private material stay in their own ontology under `~/.owler/`.

## Reporting a bug

Use the **Bug report** form under Issues → New issue. It asks for `owler --version`, `owler --json doctor` (remove
anything private), the command you ran and its output. Ideas go in the **Feature request** form. Security problems:
see `SECURITY.md`, never a public issue.
