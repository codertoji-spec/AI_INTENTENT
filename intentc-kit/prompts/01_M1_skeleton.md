# M1: Skeleton
Goal: installable package with models, storage and first CLI commands.
No LLM code, no hooks.

## Tasks
1. pyproject.toml: name intentc, entry `intentc = intentc.cli:app`,
   deps typer, pydantic>=2, ruamel.yaml; dev: pytest, hypothesis, ruff, mypy.
2. models.py
   - Enums: IntentKind(goal, constraint, decision, rejected_alternative,
     assumption); IntentStatus(proposed, approved, superseded, rejected);
     Speaker(user, agent); CheckType(pytest, hypothesis, semgrep);
     CheckStatus(proposed, approved, stale, unverifiable);
     Verdict(verified, failed, unverified, stale)
   - Source: session_id, transcript_path, message_index, quote, speaker
   - IntentAtom: id ^INT-\d{4}$, kind, statement, rationale, scope (globs,
     default ["**"]), status, supersedes, confidence 0..1, source, checks,
     created_at, updated_at
   - Check: id ^CHK-\d{4}$, intent_id, type, path, status, hash, unverifiable_reason
   - ReceiptEntry, Receipt(created_at, git_sha, entries, intent_changes, summary)
3. store.py IntentStore(root)
   - init(force=False): create .intent/ tree, default config.yaml,
     .intent/.gitignore with `sessions/` and `intentc.log`. Idempotent.
   - next_intent_id / next_check_id (INT-0001, INT-0003 -> INT-0004)
   - save/load/list for intents and checks
   - Atomic writes (temp file + os.replace); keep YAML comments
   - find_root(): walk up from cwd to find .intent/
4. Default config.yaml:
   provider: claude-cli
   model: null
   extraction: {min_confidence: 0.6}
   cost_warning_tokens: 200000
   protected_paths: [".intent/checks", ".intent/intents", ".intent/manifest.lock"]
5. cli.py: `intentc init [--force]`, `list [--status] [--json]`,
   `show ID [--json]`, `--version`. Friendly error if no .intent/.
6. Logging helper to .intent/intentc.log.

## Tests
YAML round-trip for every model; comments survive re-save; id sequencing;
init idempotency and --force; find_root from nested dir; invalid ids rejected;
CLI via CliRunner incl. --json; Hypothesis round-trip property test.

## Acceptance
`pipx install .` works; pytest, ruff, mypy (models, store) pass;
examples/intent_example.yaml loads.
