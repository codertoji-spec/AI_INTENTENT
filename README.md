# intentc: the Intent Compiler

Capture what you meant while working with AI, turn it into checks the AI cannot
edit, and attach a receipt to every change so you review only exceptions.

**Status: milestone 1 of 7.** Storage and basic commands only. Capture,
extraction, check generation and enforcement are not built yet.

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

Every command takes `--json` and exits non-zero on failure.

## Development

```bash
uv sync
```

```bash
uv run pytest && uv run ruff check && uv run mypy
```

Milestone prompts are in `intentc-kit/prompts/`.
