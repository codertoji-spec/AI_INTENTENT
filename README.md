# intentc: the Intent Compiler

Capture what you meant while working with AI, turn it into checks the AI cannot
edit, and attach a receipt to every change so you review only exceptions.

**Status: all 7 milestones are built.** The demo works from start to finish with real AI,
and `extract` was measured on a few short conversations ([results](bench/RESULTS.md)).
How good the generated checks are has not been measured.

## Demo and benchmark

`uv run scripts/demo.sh` runs the whole loop on a [small users API](examples/demo_app/README.md)
in about a minute. It needs Semgrep, but no login.

In a [small benchmark](bench/RESULTS.md) of ten hand-written patches, intentc caught 3 of 4
violations, blocked 2 of 2 attempts to tamper, and raised 1 false alarm on 4 correct
patches. The app, checks and patches have the same author, so expect worse in real use.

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
| `intentc install [--git-hook]` | Record Claude Code sessions and guard `.intent/` (adds hooks to `.claude/settings.local.json`, after a backup). `--git-hook` also checks approved files before each commit. |
| `intentc uninstall` | Remove those hooks. Your other hooks and `.intent/` are kept. |
| `intentc sessions` | List recorded sessions. |
| `intentc extract [--session ID] [--dry-run] [--yes]` | Find intents in new sessions and save them as proposed. `--dry-run` explains what was dropped. |
| `intentc reject INT-0001 [--reason "..."]` | Reject a proposed intent. |

Sessions are stored in `.intent/sessions/`, which is gitignored. Common secret
formats are redacted before anything is written, but no filter catches everything.
| `intentc compile [ID]... [--all-approved] [--yes]` | Generate a check for approved intents, saved as proposed. |
| `intentc approve INT-0001 [--checks]` | Review and approve an intent, or with `--checks` its check too. Humans only. |
| `intentc edit INT-0001` | Change an intent in `$EDITOR`. An approved one is replaced by a new intent. Humans only. |
| `intentc verify [--ci] [--integrity-only]` | Check that approved files are unchanged, run the approved checks in a temporary copy, and write a receipt to `.intent/receipts/`. |
| `intentc receipt [--pr]` | Show the last receipt and what became stale since. `--pr` prints Markdown. |

`extract` sends the redacted conversation to Claude through `claude -p`, so it needs
the Claude Code CLI, logged in once with `/login`. It counts against your plan.

`compile` sends Claude the intent, the public interface of the code in scope, and, in a
separate call, that source code, to make a version that breaks the rule. A check is kept
only if it fails on the broken version. **This runs AI-written code on your computer
before you have reviewed it.** It runs in a temporary copy, without `.env` files or
secret-looking environment variables, but it is not a sandbox.

## What the guard can and cannot do

The guard blocks Claude Code from changing `.intent/` or its own settings, and from
approving anything. It blocks when in doubt, so it sometimes refuses a harmless command.

It reads commands as text, so a script that builds the path while running can get past
it. `manifest.lock` holds a fingerprint of every approved file, and `verify` reports any
that changed. A script could rewrite the manifest too, so commit `.intent/` to git and
look at changes to it in review: that history is the final safeguard.

## Results

- **verified**: every approved check for the intent passed.
- **failed**: a check found a violation, or could not run.
- **unverified**: there is no approved check, or it was skipped.
- **stale**: the code in scope changed after the receipt was written.

`verify` exits with 0 if nothing failed, 1 if a check failed or an approved file was
changed, and 2 if intentc itself could not do its work. It never calls an LLM.
`examples/ci/intentc.yml` is a GitHub Action that runs it on pull requests.

## Requirements for checks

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
