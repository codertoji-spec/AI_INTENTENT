# M3: Intent extraction (hardest milestone)
Goal: turn sessions into accurate, sourced, proposed intents.

## Pipeline
1. Load events, redact again.
2. Chunk by messages (~6k tokens, 2-message overlap), keep indexes.
3. Call LLM with EXTRACTION_PROMPT + JSON schema per chunk.
4. Validate each candidate:
   a. quote must appear in that message (normalize whitespace/case), else discard
   b. speaker=agent only if accepted_by_user_index points to a later user
      message that clearly accepts it
   c. confidence < min_confidence -> discard
5. Dedupe/supersession vs existing intents with RELATION_PROMPT:
   duplicate -> skip; supersedes -> new intent with supersedes=target
   (old intent changes only on human approval in M5)
6. Save as proposed with full Source; mark session extracted.

Cost guard: estimate tokens; above cost_warning_tokens ask (skip with --yes).
CLI: `intentc extract [--session ID|--all-pending] [--dry-run] [--yes] [--json]`,
`intentc reject ID [--reason]`. --dry-run shows why each candidate was kept/dropped.

## EXTRACTION_PROMPT
You extract durable developer intent from a conversation between a developer
(user) and an AI coding assistant. An intent is a statement that should remain
true about the software after the conversation ends. Kinds:
- goal: what the software must achieve
- constraint: something that must always or never be true
- decision: a chosen approach
- rejected_alternative: an option explicitly ruled out
- assumption: something treated as given
Extract ONLY binding statements: stated as a requirement/decision by the user,
or an assistant proposal the user clearly accepted.
NOT binding: brainstorming/questions ("maybe Redis?"), temporary steps
("show me the file"), debugging chatter ("try printing x"), unaccepted
assistant suggestions, vague wishes ("make it nice").
If a later message reverses an earlier one, extract only the final version.
For each intent return: kind, statement (one clear testable sentence),
rationale, scope (globs or ["**"]), message_index, speaker,
accepted_by_user_index, quote (EXACT 5-25 word substring), confidence.
Return {"intents": [...]} or {"intents": []}. Never invent quotes.
Never merge two different rules.

## RELATION_PROMPT
Compare a NEW candidate with EXISTING intents. "duplicate" if same meaning,
"supersedes" if it changes/replaces one, else "new".
Return {"relation":..., "target_id":..., "reason":...}.

## Tests and evaluation
Recorded LLM fixtures; tests for quote validation, agent acceptance,
confidence, dedupe, supersession, overlap duplicates.
scripts/eval_extraction.py: run on examples/sample_transcript.jsonl, compare
with examples/expected_intents.yaml, print precision/recall.
Target: precision >= 0.85, recall >= 0.75. Iterate on prompt until met.
