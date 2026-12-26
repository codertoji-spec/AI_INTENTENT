# M4: Check compiler
Goal: generate a check per intent and prove it can fail.

## Isolation
Compiler gets ONLY the intent + a public interface summary of files in scope
(built with `ast`: module paths, signatures, type hints, docstrings, route
decorators). NO function bodies, NO transcript, NO agent reasoning.

## Check type rules
- never/always X in code -> semgrep
- invariants over inputs -> hypothesis
- specific behaviour -> pytest
- decisions like "use SQLite" -> semgrep or import/config pytest
- too vague -> unverifiable with reason

## Output
.intent/checks/test_int_0001.py with @pytest.mark.intent("INT-0001")
(register marker in .intent/checks/conftest.py);
.intent/checks/int_0001.semgrep.yaml with rule id intent-INT-0001.
Check saved as proposed.

## Validation
1. Syntax (ast.parse / semgrep --validate)
2. pytest --collect-only
3. Mutation sanity: separate LLM call produces a minimal violating patch or
   stub; apply in a temp copy; check MUST fail, else regenerate
4. Run on real code, record result (failure = information)
Max 3 attempts, then unverifiable.

## COMPILE_PROMPT
You write independent verification checks for software requirements. You see
the requirement and the code's public interface, never its implementation.
Write a check that FAILS if any reasonable implementation violates the
requirement and PASSES if it is satisfied. Prefer Hypothesis for invariants
and Semgrep for "never do X". Don't test implementation details or mock the
thing under test. Keep it short; a human must approve it in under a minute.
Return {"check_type":..., "filename":..., "content":..., "explanation":...}.

## CLI
`intentc compile [IDs] [--all-approved] [--json]` (approved intents only)

## Tests
Interface never has bodies; fixtures: valid check, can't-fail check
(rejected), syntax error (retry), vague (unverifiable); temp dirs cleaned.
