# intentc: the Intent Compiler

Capture what you meant while working with AI, turn it into checks the AI cannot
edit, and attach a receipt to every change so you review only exceptions.

**Status: milestone 4 of 7.** Storage, session capture, intent extraction and check
generation work, but the AI steps have only been tested with recorded replies.
Approval and enforcement are not built yet: until then, approve an intent by setting
`status: approved` in its file.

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
| `intentc compile [ID]... [--all-approved] [--yes]` | Generate a check for approved intents, saved as proposed. |

`extract` sends the redacted conversation to Claude through `claude -p`, so it needs
the Claude Code CLI, logged in once with `/login`. It counts against your plan.

`compile` sends Claude the intent, the public interface of the code in scope, and, in a
separate call, that source code, to make a version that breaks the rule. A check is kept
only if it fails on the broken version. **This runs AI-written code on your computer
before you have reviewed it.** It runs in a temporary copy, without `.env` files or
secret-looking environment variables, but it is not a sandbox.

Checks need `pytest` and `hypothesis` in your project's environment, and
[Semgrep](https://semgrep.dev) for some rules: `uv tool install semgrep`.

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
