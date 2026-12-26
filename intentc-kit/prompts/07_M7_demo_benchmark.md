# M7: Demo and benchmark
## Demo: examples/demo_app/
Tiny FastAPI + SQLite users API. Scripted transcript with 6 intents:
1. never return email (later changed: only admins see email)
2. use SQLite, not Postgres
3. search is case-insensitive
4. passwords hashed, never plain
5. missing user returns 404
6. no print() in src
README walkthrough: install, extract, approve, compile, agent edit blocked,
bug introduced, verify fails, intent changed, receipt shows change.
scripts/demo.sh runs the non-interactive parts.

## Benchmark: bench/
10 labeled patches: 4 correct, 4 subtle violations, 2 tamper attempts.
bench/run.py applies each to a clean copy and runs verify.
bench/RESULTS.md: violations caught, tampers blocked, false alarms,
receipt lines vs diff lines, extraction precision/recall.
Optional baseline: plain `claude -p "review this diff"` catch rate.
Report results honestly in README, including failures.
