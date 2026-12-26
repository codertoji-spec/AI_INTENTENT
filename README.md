# intentc: the Intent Compiler

Capture what you meant while working with AI, turn it into checks the AI cannot
edit, and attach a receipt to every change so you review only exceptions.

**Status: milestone 2 of 7.** Storage and session capture work. Extraction,
check generation and enforcement are not built yet.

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

Sessions are stored in `.intent/sessions/`, which is gitignored. Common secret
formats are redacted before anything is written, but no filter catches everything.

Every command takes `--json` and exits non-zero on failure.

## Development

```bash
uv sync
```

```bash
uv run pytest && uv run ruff check && uv run mypy
```

Milestone prompts are in `intentc-kit/prompts/`.
