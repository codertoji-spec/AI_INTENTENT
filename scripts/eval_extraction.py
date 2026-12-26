"""Measure extraction accuracy with real LLM calls. Run: uv run scripts/eval_extraction.py

An extracted intent is correct if an expected one has the same kind, the same message
and a content word in common. Read the printed pairs: word overlap is only a rough test.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from intentc.capture.claude_code import ClaudeCodeAdapter
from intentc.extract import extract
from intentc.llm import ClaudeCli, LLMError
from intentc.models import IntentAtom

EXAMPLES = Path(__file__).parent.parent / "intentc-kit" / "examples"
COMMON = {"must", "never", "always", "should", "user", "users", "with", "from", "stored"}


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.lower())) - COMMON


def score(
    found: list[IntentAtom], expected: list[dict[str, Any]]
) -> tuple[list[tuple[IntentAtom, dict[str, Any]]], list[IntentAtom], list[dict[str, Any]]]:
    """Return matched pairs, wrong extractions and missed intents."""
    missed = list(expected)
    pairs, wrong = [], []
    for intent in found:
        for want in missed:
            if (
                intent.kind == want["kind"]
                and intent.source.message_index == want["message_index"]
                and words(intent.statement) & words(want["statement"])
            ):
                pairs.append((intent, want))
                missed.remove(want)
                break
        else:
            wrong.append(intent)
    return pairs, wrong, missed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Claude model; default is your Claude Code default")
    args = parser.parse_args()
    transcript = EXAMPLES / "sample_transcript.jsonl"
    expected = YAML(typ="safe").load(EXAMPLES / "expected_intents.yaml")["expected"]
    messages = list(ClaudeCodeAdapter().iter_transcript(transcript))
    try:
        result = extract(ClaudeCli(args.model), messages, [], transcript.name, 0.6)
    except LLMError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    pairs, wrong, missed = score(result.kept, expected)
    for intent, want in pairs:
        print(f"ok      {intent.statement}\n        expected: {want['statement']}")
    for intent in wrong:
        print(f"wrong   [{intent.kind}, message {intent.source.message_index}] {intent.statement}")
    for want in missed:
        print(f"missed  [{want['kind']}, message {want['message_index']}] {want['statement']}")
    for drop in result.dropped:
        print(f"dropped {drop.statement} ({drop.reason})")
    precision = len(pairs) / len(result.kept) if result.kept else 0.0
    recall = len(pairs) / len(expected)
    print(f"\nprecision {precision:.2f} (target 0.85)   recall {recall:.2f} (target 0.75)")
    return 0 if precision >= 0.85 and recall >= 0.75 else 1


if __name__ == "__main__":
    sys.exit(main())
