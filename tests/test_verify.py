import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_models_yaml import make_intent
from typer.testing import CliRunner

from intentc import manifest
from intentc.approval import approve_check, approve_intent
from intentc.cli import app
from intentc.models import (
    Check,
    CheckStatus,
    CheckType,
    IntentChange,
    Receipt,
    ReceiptEntry,
    Verdict,
)
from intentc.store import IntentStore
from intentc.verify import last_receipt, to_markdown

runner = CliRunner()
needs_semgrep = pytest.mark.skipif(not shutil.which("semgrep"), reason="semgrep not installed")

CODE = """def shout(text):
    return text.upper()


def whisper(text):
    return text
"""


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IntentStore:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/words.py").write_text(CODE)
    store = IntentStore(tmp_path)
    store.init()
    return store


def add(store: IntentStore, number: int, body: str | None = None, **changes: Any) -> None:
    """Add an approved intent, with an approved check if there is a body."""
    intent_id = f"INT-{number:04d}"
    intent = make_intent(id=intent_id, statement=f"Rule {number}.", **changes)
    store.save_intent(intent)
    approve_intent(store, intent)
    if body is None:
        return
    is_rule = body.startswith("rules:")
    name = f"int_{number:04d}"
    check = Check(
        id=f"CHK-{number:04d}",
        intent_id=intent_id,
        type=CheckType.SEMGREP if is_rule else CheckType.PYTEST,
        path=f".intent/checks/{f'{name}.semgrep.yaml' if is_rule else f'test_{name}.py'}",
    )
    if not is_rule:
        body = f'import pytest\n\n@pytest.mark.intent("{intent_id}")\n{body}'
    store.save_compiled(check, body)
    approve_check(store, intent, check, body.encode())


def rule(number: int, pattern: str) -> str:
    return (
        f"rules:\n  - id: intent-INT-{number:04d}\n    message: m\n    languages: [python]\n"
        f"    severity: ERROR\n    pattern: {pattern}\n"
    )


def verify(*args: str) -> tuple[int, dict[str, Any]]:
    result = runner.invoke(app, ["verify", "--json", *args])
    return result.exit_code, json.loads(result.stdout)


def entries(data: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return {e["intent_id"]: (e["verdict"], e["detail"]) for e in data["receipt"]["entries"]}


PASSING = "def test_ok():\n    from words import shout\n    assert shout('a') == 'A'\n"


def test_every_kind_of_result(store: IntentStore) -> None:
    add(store, 1, PASSING)
    secret = "hunter2" + "abcdef"
    add(
        store,
        2,
        "def test_quiet():\n    from words import whisper\n"
        f"    assert whisper('A') == 'a', 'password={secret}'\n",
    )
    add(store, 3, "def test_gone():\n    pass\n\nfrom words import missing\n")
    add(store, 4, "@pytest.mark.skip\ndef test_later():\n    pass\n")
    add(store, 5)
    add(store, 6, "def test_a():\n    open('made.txt', 'w').close()\n")
    vague = Check(
        id="CHK-0007",
        intent_id="INT-0007",
        type=None,
        status=CheckStatus.UNVERIFIABLE,
        unverifiable_reason="too vague",
    )
    add(store, 7)
    store.save_check(vague)
    store.save_intent(make_intent(id="INT-0008"))  # only proposed, so not reported

    code, data = verify()
    found = entries(data)
    assert code == 1 and data["ok"] is False
    assert found["INT-0001"] == ("verified", "")
    assert found["INT-0002"][0] == "failed" and "test_quiet failed" in found["INT-0002"][1]
    assert secret not in json.dumps(data) and "REDACTED" in found["INT-0002"][1]
    assert found["INT-0003"] == ("failed", "the check could not run")
    assert found["INT-0004"] == ("unverified", "test_later was skipped")
    assert found["INT-0005"] == ("unverified", "no approved check")
    assert found["INT-0006"][0] == "verified"
    assert found["INT-0007"] == ("unverified", "cannot be checked: too vague")
    assert data["receipt"]["summary"] == "7 intents · 2 verified · 2 failed · 3 unverified"
    assert not (store.root / "made.txt").exists()  # checks ran in a copy

    files = sorted(p.suffix for p in (store.dir / "receipts").iterdir())
    assert files == [".json", ".md"]
    shown = runner.invoke(app, ["receipt"]).stdout
    assert shown.index("INT-0002") < shown.index("INT-0004")  # failures first
    assert "INT-0001" not in shown


@needs_semgrep
def test_semgrep_results_with_locations(store: IntentStore) -> None:
    add(store, 1, rule(1, "$X.upper()"))
    add(store, 2, rule(2, "print(...)"))
    add(store, 3, PASSING)
    code, data = verify()
    assert code == 1
    assert entries(data) == {
        "INT-0001": ("failed", "found in src/words.py:2"),
        "INT-0002": ("verified", ""),
        "INT-0003": ("verified", ""),
    }
    (store.root / "src/broken.py").write_text("def (:\n    print(1)\n")
    _, data = verify()
    assert entries(data)["INT-0002"] == ("unverified", "Semgrep could not read src/broken.py")


@needs_semgrep
def test_semgrep_scans_the_copy_inside_another_git_repo(
    store: IntentStore, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    outer = tmp_path_factory.mktemp("outer")
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    monkeypatch.setattr("tempfile.tempdir", str(outer))
    add(store, 1, rule(1, "$X.upper()") + '    paths: {include: ["src/**"]}\n')
    assert entries(verify()[1])["INT-0001"] == ("failed", "found in src/words.py:2")
    (store.root / "src").rename(store.root / "lib")
    assert entries(verify()[1])["INT-0001"] == ("unverified", "Semgrep found no files to scan")


def test_exit_codes(store: IntentStore, monkeypatch: pytest.MonkeyPatch) -> None:
    assert verify()[0] == 0  # nothing to check
    add(store, 1, PASSING)
    assert verify("--ci")[0] == 0
    add(store, 2)
    assert verify("--ci")[0] == 0  # unverified is allowed by default
    config = store.dir / "config.yaml"
    config.write_text(config.read_text().replace("unverified: false", "unverified: true"))
    assert verify("--ci")[0] == 1
    assert verify()[0] == 0

    config.write_text("nonsense: 1\n")
    assert runner.invoke(app, ["verify"]).exit_code == 2

    count = len(list((store.dir / "receipts").iterdir()))
    (store.checks_dir / "test_int_0001.py").write_text("")
    code, data = verify()
    assert code == 1 and "receipt" not in data  # integrity comes first
    assert len(list((store.dir / "receipts").iterdir())) == count


def test_missing_interpreter_is_an_internal_error(
    store: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(store, 1, PASSING)
    python = store.root / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    result = runner.invoke(app, ["verify"])
    assert result.exit_code == 2 and "pytest" in result.stderr


def test_stale_after_a_change_in_scope(store: IntentStore) -> None:
    (store.root / "src/other.py").write_text("x = 1\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    add(store, 1, PASSING, scope=["src/words.py"])
    add(store, 2, scope=["src/words.py"])
    _, data = verify()
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    assert data["receipt"]["git_sha"] == head.strip()
    assert data["receipt"]["uncommitted_changes"] is False  # .intent/ does not count

    def shown() -> dict[str, Any]:
        receipt = json.loads(runner.invoke(app, ["receipt", "--json"]).stdout)
        return {e["intent_id"]: e["verdict"] for e in receipt["entries"]}

    (store.root / "src/other.py").write_text("x = 2\n")
    assert shown() == {"INT-0001": "verified", "INT-0002": "unverified"}
    (store.root / "src/words.py").write_text(CODE + "\n# edited\n")
    assert shown() == {"INT-0001": "stale", "INT-0002": "unverified"}
    assert "was verified, but the code changed" in runner.invoke(app, ["receipt", "--last"]).stdout
    _, data = verify()
    assert data["receipt"]["uncommitted_changes"] is True
    assert shown()["INT-0001"] == "verified"


def test_intent_changes_are_reported_once(store: IntentStore) -> None:
    add(store, 1)
    assert verify()[1]["receipt"]["intent_changes"] == []
    add(store, 2, supersedes="INT-0001")
    _, data = verify()
    assert data["receipt"]["intent_changes"] == [
        {
            "old_id": "INT-0001",
            "new_id": "INT-0002",
            "old_statement": "Rule 1.",
            "new_statement": "Rule 2.",
        }
    ]
    assert list(entries(data)) == ["INT-0002"]
    # Pretend that this receipt is older, so that the next one does not replace it.
    for path in (store.dir / "receipts").glob("*.json"):
        path.rename(path.with_name("20000101T000000Z-x.json"))
    assert verify()[1]["receipt"]["intent_changes"] == []


def test_damaged_receipts_are_skipped(store: IntentStore) -> None:
    verify()
    (store.dir / "receipts/99990101T000000Z-x.json").write_text("{")
    receipt = last_receipt(store)
    assert receipt is not None and receipt.summary == "0 intents"


def test_no_receipt_yet(store: IntentStore) -> None:
    result = runner.invoke(app, ["receipt"])
    assert result.exit_code == 1 and "No receipt yet" in result.stderr
    assert manifest.find_problems(store) == {}


def test_markdown_snapshot() -> None:
    receipt = Receipt(
        created_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
        git_sha="0123456789abcdef",
        uncommitted_changes=True,
        summary="3 intents · 1 verified · 1 failed · 1 unverified",
        entries=[
            ReceiptEntry(
                intent_id="INT-0002",
                statement="Use SQLite.",
                verdict=Verdict.VERIFIED,
                check_ids=["CHK-0002"],
            ),
            ReceiptEntry(
                intent_id="INT-0008",
                statement="Photos | under\n5MB, ask @bob <b>",
                verdict=Verdict.UNVERIFIED,
                detail="no approved check",
            ),
            ReceiptEntry(
                intent_id="INT-0007",
                statement="Only admins see email.",
                verdict=Verdict.FAILED,
                check_ids=["CHK-0009"],
                detail="test_x failed: `found` @bob",
            ),
        ],
        intent_changes=[
            IntentChange(
                old_id="INT-0001",
                new_id="INT-0007",
                old_statement="Never show email",
                new_statement="Only admins see email",
            )
        ],
    )
    assert (
        to_markdown(receipt)
        == """### intentc receipt
**3 intents · 1 verified · 1 failed · 1 unverified**

**Needs you**
- ❌ INT-0007 "Only admins see email."
  `test_x failed: 'found' @bob`
- ⚠️ INT-0008 "Photos \\| under 5MB, ask @\u200bbob &lt;b>"
  `no approved check`

**Intent changes**
- INT-0001 → INT-0007 "Never show email" → "Only admins see email" (approved by human)

<details><summary>All intents</summary>

| Intent | Result | Checks |
| --- | --- | --- |
| INT-0002 Use SQLite. | ✅ verified | CHK-0002 |
| INT-0008 Photos \\| under 5MB, ask @\u200bbob &lt;b> | ⚠️ unverified | - |
| INT-0007 Only admins see email. | ❌ failed | CHK-0009 |

</details>

commit 0123456 with uncommitted changes, 2026-12-27 09:00 UTC
"""
    )
