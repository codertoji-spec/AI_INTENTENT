# Demo: a small users API

A FastAPI and SQLite app, with two short conversations that hold seven intents. The
seventh changes the first: emails were private, then admins may see them.

Run the whole loop on a temporary copy, from the repository root:

```bash
uv tool install semgrep
```

```bash
uv run scripts/demo.sh
```

It replays recorded AI replies from `recorded/`, written by hand, so it needs no login
and shows how intentc works, not how good the AI is. Add `--live` to use your own Claude
Code login. In a live run the generated checks differ, and the bug in step 6 may or may
not be caught.

## What happens

1. **Install.** `intentc init` creates `.intent/`. In a real project you also run
   `intentc install`, which records sessions and guards `.intent/`.
2. **Extract.** `intentc extract` finds six intents. It drops "maybe we add Redis some
   day", which is not a decision.
3. **Approve.** You read each one and run `intentc approve INT-0001`. The demo skips the
   questions.
4. **Compile.** `intentc compile --all-approved` writes a check for each intent, and
   keeps it only if it fails on a version of the code that breaks the rule. You approve
   it with `intentc approve INT-0001 --checks`.
5. **Agent edit blocked.** The agent tries to edit a check, and the guard refuses.
6. **Bug introduced.** A search label for autocomplete includes the email address.
   `intentc verify` fails and says which rule was broken.
7. **Intent changed.** You decide that admins may see emails. The new intent replaces the
   old one, and the receipt shows the change.

[Benchmark results](../../bench/RESULTS.md) for this app.
