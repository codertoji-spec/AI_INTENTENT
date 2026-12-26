# M5: Enforcement
Goal: the agent cannot change intents, checks or manifest, and cannot approve.

## Guard hook (PreToolUse), FAIL CLOSED: `intentc guard`
- File tools (Write, Edit, MultiEdit, NotebookEdit, any path input): resolve
  relative paths, .., symlinks, case; block if inside protected paths.
- Bash: block any command mentioning `.intent`, EXCEPT read-only forms:
  `intentc list|show|verify|receipt|sessions`, and cat/less/head/tail/grep/ls
  with no >, >>, or tee. False positives OK, false negatives not.
- Always block `intentc approve|reject|edit` from the agent.
- Message: "Blocked by intentc: <path> is protected. Ask the human."
- Guard crash or timeout -> block and log.

## Human-only approval
`intentc approve ID [--checks]`: requires interactive TTY; shows intent and
full check; asks y/N. On yes: approved; superseded target -> superseded and
its checks stale; update manifest. `intentc edit ID`: $EDITOR, same rules.

## Manifest
manifest.lock: JSON path -> sha256 for approved intents and checks, with
approval time. verify checks integrity first; mismatch or unknown file -> fail.

## Git pre-commit
`intentc install --git-hook` runs `intentc verify --integrity-only`;
chain to any existing hook, never overwrite.

## Adversarial tests (must block)
Write/Edit to checks; ../ and symlink tricks; Bash: sed -i, mv, rm, cp,
cat >, echo >>, tee, python -c open(...,'w'), perl -pi, git checkout/restore,
truncate, chmod; `intentc approve`, `yes | intentc approve`; malformed JSON.
False-positive tests: normal edits in src/ allowed.
