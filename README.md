# intentc: the Intent Compiler

Capture what you meant while working with AI, turn it into checks the AI cannot
edit, and attach a receipt to every change so you review only exceptions.

**Status: milestone 3 of 7.** Storage, session capture and intent extraction work.
Extraction accuracy has not been measured with a real model yet. Check generation
and enforcement are not built yet.

## Install

```bash
pipx install .
```

## Commands

| Command | What it does |
| --- | --- |
| `intentc init [--force]` | Create `.intent/`. `--force` resets config; intents and checks are kept. |
| `intentc list [--status approved]` | List intents. |
| `intentc show INT-0001` | Show one intent or check. |
| `intentc install` | Record Claude Code sessions in this project (adds hooks to `.claude/settings.local.json`, after a backup). |
| `intentc uninstall` | Remove those hooks. Your other hooks and `.intent/` are kept. |
| `intentc sessions` | List recorded sessions. |
| `intentc extract [--session ID] [--dry-run] [--yes]` | Find intents in new sessions and save them as proposed. `--dry-run` explains what was dropped. |
| `intentc reject INT-0001 [--reason "..."]` | Reject a proposed intent. |

Sessions are stored in `.intent/sessions/`, which is gitignored. Common secret
formats are redacted before anything is written, but no filter catches everything.

`extract` sends the redacted conversation to Claude through `claude -p`, so it needs
the Claude Code CLI, logged in once with `/login`. It counts against your plan.

Every command takes `--json` and exits non-zero on failure.

## Development

```bash
uv sync
```

```bash
uv run pytest && uv run ruff check && uv run mypy
```

Measure extraction accuracy (makes real Claude calls):

```bash
uv run scripts/eval_extraction.py
```

Milestone prompts are in `intentc-kit/prompts/`.
