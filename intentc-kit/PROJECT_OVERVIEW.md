# intentc: the Intent Compiler

## One line
Capture what you meant while working with AI, turn it into checks the AI
cannot edit, and attach a receipt to every change so you review only exceptions.

## Why
Generating code with AI is cheap; verifying it is the bottleneck. Intent
("never return emails", "use SQLite") lives in chat and is forgotten.
Agents sometimes "fix" failing tests by editing the tests.

## Core rule
The AI that writes the code never grades itself.

## The loop
1. You chat with the AI normally.
2. intentc extracts intents -> .intent/intents/
3. A separate, isolated AI call compiles each intent into a check -> .intent/checks/
4. A hook blocks the coding AI from touching intents or checks.
5. `intentc verify` runs checks and writes a receipt: "6 intents · 5 verified · 1 exception".

## Changing intent
Only a human can. New intent supersedes the old one (history kept), new check
is generated and approved, receipt shows "Intent changed: A -> B".

## MVP scope
Python projects, Claude Code only, pytest/Hypothesis/Semgrep, plain files.

## Timeline (part-time 10-15 h/week)
M1 2-3 days · M2 1 wk · M3 2-3 wk · M4 2 wk · M5 1 wk · M6 1 wk · M7 1 wk

## Cost
Claude Pro. intentc's own AI calls use `claude -p`, so no extra API cost.

## Later ideas (do NOT build yet)
MCP server, "why" search, conflict detector, rule packs, document receipts.
