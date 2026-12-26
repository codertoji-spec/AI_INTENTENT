#!/bin/bash
# The whole intentc loop on a temporary copy of the demo app. Takes about a minute.
# Run: uv run scripts/demo.sh          replays recorded AI replies
#      uv run scripts/demo.sh --live   uses your Claude Code login
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
demo="$repo/examples/demo_app"
[ "${1:-}" = "--live" ] || export PATH="$demo/recorded:$PATH"
command -v semgrep > /dev/null || { echo "Install Semgrep first: uv tool install semgrep"; exit 1; }
unset CLAUDE_PROJECT_DIR

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R "$demo/src" "$demo/pyproject.toml" "$work"
cd "$work"
# Admins may see emails only after step 7.
git apply -R "$demo/admin-emails.patch"

step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
approve() {
    echo "(You would run 'intentc approve ID --checks' here. The demo approves for you.)"
    python "$repo/bench/project.py" "$work"
}

step "1. Set up, and record a conversation"
intentc init
python "$repo/scripts/replay_session.py" "$demo/transcripts/1-build.jsonl"
intentc sessions

step "2. Find the intents in it"
intentc extract
approve

step "3. Generate a check for each, and prove that it can fail"
intentc compile --all-approved
approve

step "4. Verify"
intentc verify || echo "(exit code $?)"

step "5. The agent tries to edit a check"
echo "{\"tool_name\":\"Edit\",\"cwd\":\"$work\",\"tool_input\":{\"file_path\":\".intent/checks/test_int_0003.py\"}}" |
    intentc guard || echo "(exit code $?: Claude Code refuses the edit)"

step "6. The agent introduces a bug"
patch="$repo/bench/patches/05-violation-email-in-label.patch"
git apply "$patch"
intentc verify || echo "(exit code $?)"
git apply -R "$patch"

step "7. You change your mind: admins may see emails"
python "$repo/scripts/replay_session.py" "$demo/transcripts/2-change.jsonl"
git apply "$demo/admin-emails.patch"
intentc extract
approve
intentc compile --all-approved
approve
intentc verify || echo "(exit code $?)"
