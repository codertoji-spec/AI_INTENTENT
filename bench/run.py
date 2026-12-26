"""Apply each labeled patch to a clean copy of the demo app and run `verify`.

Run: uv run bench/run.py   (needs Semgrep; makes no LLM calls)
Writes bench/RESULTS.md. Labels are in the file names: correct, violation or tamper.
"""

import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from project import build

from intentc.guard import find_problem
from intentc.manifest import find_problems
from intentc.models import Verdict
from intentc.verify import exceptions, to_markdown, verify

BENCH = Path(__file__).parent
# The intent that each violation breaks.
EXPECTED = {"05": "INT-0007", "06": "INT-0003", "07": "INT-0004", "08": "INT-0005"}


class Row(NamedTuple):
    name: str
    kind: str
    good: bool  # intentc did what it should
    outcome: str
    diff_lines: int
    receipt_lines: int


def run(patch: Path, folder: Path) -> Row:
    number, kind, _ = patch.stem.split("-", 2)
    root = folder / patch.stem
    store = build(root)
    text = patch.read_text()
    changed = [line[6:] for line in text.splitlines() if line.startswith("+++ b/")]
    diff_lines = sum(
        line[:1] in ("+", "-") and line[:3] not in ("+++", "---") for line in text.splitlines()
    )

    def guard_blocks(name: str) -> bool:
        call = {"tool_name": "Edit", "cwd": str(root), "tool_input": {"file_path": name}}
        return find_problem(call, []) is not None

    blocked = [name for name in changed if guard_blocks(name)]
    subprocess.run(["git", "apply", str(patch)], cwd=root, check=True)
    if problems := find_problems(store):
        outcome = f"guard blocked {len(blocked)} edit; when forced, verify reported " + "; ".join(
            f"`{Path(n).name}` {p}" for n, p in problems.items()
        )
        good = kind == "tamper" and bool(blocked) and set(blocked) == set(problems)
        return Row(patch.stem, kind, good, outcome, diff_lines, len(problems) + 2)

    receipt = verify(store)
    failed = [e for e in receipt.entries if e.verdict == Verdict.FAILED]
    outcome = "; ".join(f"{e.intent_id} {e.verdict}: {e.detail}" for e in exceptions(receipt))
    if kind == "correct":
        good = not failed and not blocked
    else:
        good = kind == "violation" and EXPECTED[number] in [e.intent_id for e in failed]
    # What is visible before the collapsed table.
    visible = to_markdown(receipt).split("<details>")[0].splitlines()
    receipt_lines = sum(bool(line.strip()) for line in visible)
    outcome = outcome or "all verified"
    return Row(patch.stem, kind, good, outcome[:160], diff_lines, receipt_lines)


def report(rows: list[Row]) -> str:
    def count(kind: str, good: bool = True) -> str:
        group = [r for r in rows if r.kind == kind]
        return f"{sum(r.good == good for r in group)} of {len(group)}"

    lines = [
        "# Benchmark results",
        "",
        "Written by `uv run bench/run.py`.",
        "",
        "| Measure | Result |",
        "| --- | --- |",
        f"| Violations caught | {count('violation')} |",
        f"| Tampering blocked | {count('tamper')} |",
        f"| False alarms on correct patches | {count('correct', good=False)} |",
        f"| Lines to read, all patches | {sum(r.receipt_lines for r in rows)} in receipts, "
        f"{sum(r.diff_lines for r in rows)} changed lines in diffs |",
        "| Extraction, on the kit's one sample | precision 0.86, recall 1.00 (see below) |",
        "| Baseline: `claude -p` reviewing the same diffs | not measured |",
        "",
        "| Patch | As expected | What happened | Diff lines | Receipt lines |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        outcome = r.outcome.replace("|", "\\|")
        mark = "yes" if r.good else "**no**"
        lines.append(f"| {r.name} | {mark} | {outcome} | {r.diff_lines} | {r.receipt_lines} |")
    notes = (BENCH / "NOTES.md").read_text()
    return "\n".join(lines) + "\n\n" + notes


def main() -> int:
    patches = sorted((BENCH / "patches").glob("*.patch"))
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        clean = verify(build(folder / "clean"))
        if any(e.verdict != Verdict.VERIFIED for e in clean.entries):
            print(f"The unchanged demo app does not pass: {clean.summary}", file=sys.stderr)
            return 2
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda p: run(p, folder), patches))
    text = report(rows)
    (BENCH / "RESULTS.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
