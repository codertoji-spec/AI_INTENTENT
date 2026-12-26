# M6: Verify and receipts
`intentc verify [--ci] [--integrity-only] [--json]`
1. Integrity check (M5), fail fast.
2. pytest on .intent/checks (JSON/JUnit output), map via intent marker;
   semgrep --json, findings = failure with file:line.
3. Stale: scope files changed since last receipt sha and check not re-run.
4. Verdicts: verified, failed, unverified, stale.
5. Intent changes since last receipt.
6. Write .intent/receipts/<time>-<sha>.md, print summary.
Exit: 0 ok, 1 failed/integrity, 2 internal. --ci fails on unverified only if
config ci.fail_on_unverified: true. CI never calls an LLM.

`intentc receipt [--pr] [--last]`: exceptions first, then intent changes,
then collapsible full table (see examples/receipt_example.md).

CI: examples/ci/intentc.yml GitHub Action: install, verify --ci, upload
receipt, optional PR comment.

Tests: marker mapping, semgrep location, stale detection in temp git repo,
exit codes, receipt snapshot tests.
