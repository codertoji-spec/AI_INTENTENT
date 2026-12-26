# M2: Capture
Goal: record Claude Code sessions as normalized events; install hooks safely.

## First
Read current Claude Code docs: hook events, settings file format, stdin JSON
fields (transcript_path, session_id, tool_name, tool_input), transcript JSONL
format. Summarize in 10 lines before coding. Follow the docs if they differ.

## Tasks
1. Event model: session_id, index, timestamp, role[user|assistant|tool],
   kind[user_message|assistant_message|tool_call|tool_result], text,
   tool_name, files_touched
2. capture/base.py AgentAdapter: parse_hook_payload(), iter_transcript()
3. capture/claude_code.py: tolerant parser, skip unknown lines, extract text
   from content blocks, files_touched from Write/Edit inputs
4. redact.py: redact before storing or sending to an LLM: sk-, ghp_, AKIA,
   xox tokens, bearer tokens, private key blocks, KEY=value lines, long
   high-entropy strings -> [REDACTED:type]. Include false-positive tests.
5. `intentc hook <event>` (hidden): read stdin, append to
   .intent/sessions/<id>.jsonl, <200 ms, never raise (fail open, log).
6. `intentc install` / `uninstall`: merge into Claude Code settings, back up
   first, idempotent, never remove user's hooks.
7. `intentc sessions [--json]`

## Tests
Fixture transcripts (kit sample + one with tool calls + one malformed);
install merge/backup/idempotency/uninstall; garbage stdin exits 0;
redaction tests.

## Acceptance
Manual run in a scratch repo: events appear, no secrets stored.
