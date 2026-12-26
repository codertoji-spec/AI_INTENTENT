import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from test_extract import FakeProvider
from test_models_yaml import make_intent
from typer.testing import CliRunner

import intentc.cli
from intentc.cli import app
from intentc.compiler import COMPILE_PROMPT, VIOLATE_PROMPT, Edit, Unusable, apply_edits
from intentc.models import CheckStatus, Verdict
from intentc.store import IntentStore

runner = CliRunner()
needs_semgrep = pytest.mark.skipif(not shutil.which("semgrep"), reason="semgrep not installed")

GOOD_CODE = 'def shout(text: str) -> str:\n    """Upper-case."""\n    return text.upper()\n'
TEST = """import pytest
from words import shout

@pytest.mark.intent("INT-0001")
def test_shout():
    assert shout("a") == {expected!r}
"""
VIOLATION = {
    "edits": [{"path": "src/words.py", "old_text": "text.upper()", "new_text": "text.lower()"}]
}


def reply(content: str, check_type: str = "pytest") -> dict[str, str]:
    return {"check_type": check_type, "content": content, "explanation": "Checks shouting."}


GOOD = reply(TEST.format(expected="A"))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IntentStore:
    root = tmp_path / "app"
    temp = tmp_path / "temp"
    (root / "src").mkdir(parents=True)
    temp.mkdir()
    (root / "src/words.py").write_text(GOOD_CODE)
    (root / ".env").write_text("DB_PASSWORD=x")
    monkeypatch.chdir(root)
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    store = IntentStore(root)
    store.init()
    store.save_intent(make_intent(statement="shout() returns upper case.", status="approved"))
    return store


def compile_with(
    monkeypatch: pytest.MonkeyPatch, *replies: Any, args: tuple[str, ...] = ("INT-0001",)
) -> tuple[Any, FakeProvider]:
    provider = FakeProvider(*replies)
    monkeypatch.setattr(intentc.cli, "ClaudeCli", lambda model: provider)
    result = runner.invoke(app, ["compile", *args])
    assert provider.replies == []
    assert not list(Path(tempfile.gettempdir()).glob("intentc-*"))  # copies are removed
    return result, provider


def test_valid_check_is_saved_as_proposed(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, provider = compile_with(monkeypatch, GOOD, VIOLATION, args=("--all-approved",))
    assert result.exit_code == 0, result.output
    check = project.load_check("CHK-0001")
    assert (check.status, check.first_result) == (CheckStatus.PROPOSED, Verdict.VERIFIED)
    assert check.path == ".intent/checks/test_int_0001.py"
    assert (project.root / check.path).read_text() == GOOD["content"]
    assert "intent(id)" in (project.checks_dir / "conftest.py").read_text()
    assert project.load_intent("INT-0001").checks == []  # linked on approval
    # The real project is untouched.
    assert (project.root / "src/words.py").read_text() == GOOD_CODE

    # The check writer sees no implementation; the saboteur sees no check.
    (system1, prompt1), (system2, prompt2) = provider.calls
    assert system1 == COMPILE_PROMPT and system2 == VIOLATE_PROMPT
    assert "def shout(text: str) -> str" in prompt1 and "text.upper()" not in prompt1
    assert "quote" not in json.loads(prompt1)["requirement"]
    assert "text.upper()" in prompt2 and "test_shout" not in prompt2

    again, _ = compile_with(monkeypatch, args=("--all-approved",))
    assert "No approved intents" in again.stdout


def test_check_that_cannot_fail_is_regenerated(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    useless = reply('import pytest\n@pytest.mark.intent("INT-0001")\ndef test_x():\n    pass\n')
    result, provider = compile_with(monkeypatch, useless, VIOLATION, GOOD, VIOLATION)
    assert result.exit_code == 0
    assert "still passed" in provider.calls[2][1]
    assert "text.lower" not in provider.calls[2][1]
    assert project.load_check("CHK-0001").status == CheckStatus.PROPOSED


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (reply("def test_x(:"), "syntax error"),
        (reply("def test_x():\n    assert False\n"), "every test function needs"),
        (reply(TEST.format(expected="A").replace("0001", "0002")), "every test function needs"),
        (reply(TEST.format(expected="A").replace("words", "nowhere")), "No module named"),
        (reply("rules: [", "semgrep"), "not a Semgrep rule file"),
        (reply("rules:\n  - id: other\n", "semgrep"), "exactly one rule"),
    ],
)
def test_broken_checks_are_retried_with_the_reason(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch, bad: Any, message: str
) -> None:
    result, provider = compile_with(monkeypatch, bad, GOOD, VIOLATION)
    assert result.exit_code == 0, result.output
    assert message in json.loads(provider.calls[1][1])["problem_with_your_previous_check"]


def test_crashing_violation_proves_nothing(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    crash = {
        "edits": [{"path": "src/words.py", "old_text": "def shout", "new_text": "1/0\ndef shout"}]
    }
    compile_with(monkeypatch, *[GOOD, crash] * 3)
    check = project.load_check("CHK-0001")
    assert check.status == CheckStatus.UNVERIFIABLE
    assert "could not run" in (check.unverifiable_reason or "")
    assert not (project.checks_dir / "test_int_0001.py").exists()


def test_vague_intent_is_unverifiable_and_can_be_retried(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    vague = {"check_type": "unverifiable", "content": "", "explanation": "Nice is subjective."}
    result, _ = compile_with(monkeypatch, vague)
    assert "unverifiable: Nice is subjective." in result.stdout
    assert project.load_check("CHK-0001").type is None

    compile_with(monkeypatch, GOOD, VIOLATION)
    assert [c.id for c in project.list_checks()] == ["CHK-0001"]
    assert project.load_check("CHK-0001").status == CheckStatus.PROPOSED


def test_failure_on_real_code_is_reported(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _ = compile_with(monkeypatch, reply(TEST.format(expected="B")), VIOLATION)
    assert "Fails on your current code" in result.stdout
    assert project.load_check("CHK-0001").first_result == Verdict.FAILED


def test_hypothesis_check_and_isolated_environment(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_API_KEY", "x")
    content = """import os
import pytest
from hypothesis import given, strategies as st
from words import shout

@pytest.mark.intent("INT-0001")
@given(st.text("abc", min_size=1))
def test_shout(text):
    assert "MY_API_KEY" not in os.environ and not os.path.exists(".env")
    assert shout(text) == text.upper()
"""
    compile_with(monkeypatch, reply(content, "hypothesis"), VIOLATION)
    assert project.load_check("CHK-0001").first_result == Verdict.VERIFIED


@needs_semgrep
def test_semgrep_check(project: IntentStore, monkeypatch: pytest.MonkeyPatch) -> None:
    rule = """rules:
  - id: intent-INT-0001
    message: no print
    languages: [python]
    severity: ERROR
    paths: {include: ["src/"]}
    pattern: print(...)
"""
    violation = {
        "edits": [
            {
                "path": "src/words.py",
                "old_text": "    return",
                "new_text": "    print(1)\n    return",
            }
        ]
    }
    invalid = reply(rule.replace("print(...)", "'print((('"), "semgrep")
    result, provider = compile_with(monkeypatch, invalid, reply(rule, "semgrep"), violation)
    assert result.exit_code == 0, result.output
    assert "does not load" in provider.calls[1][1]
    check = project.load_check("CHK-0001")
    assert (check.path, check.first_result) == (
        ".intent/checks/int_0001.semgrep.yaml",
        Verdict.VERIFIED,
    )


def test_refusals(project: IntentStore, monkeypatch: pytest.MonkeyPatch) -> None:
    project.save_intent(make_intent(id="INT-0002"))
    result, _ = compile_with(monkeypatch, args=("INT-0002",))
    assert result.exit_code == 1 and "approve it first" in result.stderr
    assert compile_with(monkeypatch, args=())[0].exit_code == 1

    compile_with(monkeypatch, GOOD, VIOLATION)
    check = project.load_check("CHK-0001")
    check.status = CheckStatus.APPROVED
    project.save_check(check)
    result, _ = compile_with(monkeypatch)
    assert result.exit_code == 1 and "already has an approved check" in result.stderr


def test_missing_pytest_is_explained(project: IntentStore, monkeypatch: pytest.MonkeyPatch) -> None:
    python = project.root / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    result, _ = compile_with(monkeypatch)
    assert result.exit_code == 1 and "need pytest and hypothesis" in result.stderr


@pytest.mark.parametrize(
    "edit",
    [
        {"path": "../out.py", "old_text": "", "new_text": "x = 1"},
        {"path": "/tmp/intentc-out.py", "old_text": "", "new_text": "x = 1"},
        {"path": "link/out.py", "old_text": "", "new_text": "x = 1"},
        {"path": ".intent/checks/a.py", "old_text": "", "new_text": "x = 1"},
        {"path": "a.py", "old_text": "", "new_text": "x = 1"},
        {"path": "a.py", "old_text": "missing", "new_text": "x"},
        {"path": "a.py", "old_text": "b", "new_text": "x"},
        {"path": "a.py", "old_text": "a = b", "new_text": "a ="},
    ],
)
def test_unsafe_or_useless_edits_are_refused(tmp_path: Path, edit: dict[str, str]) -> None:
    copy = tmp_path.resolve() / "copy"
    copy.mkdir()
    (copy / "a.py").write_text("a = b\nb = 1\n")
    (tmp_path / "outside").mkdir()
    (copy / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(Unusable):
        apply_edits(copy, [Edit(**edit)])
    assert not (tmp_path / "out.py").exists() and not list((tmp_path / "outside").iterdir())
    assert not Path("/tmp/intentc-out.py").exists()


def test_new_file_edit(tmp_path: Path) -> None:
    apply_edits(tmp_path.resolve(), [Edit(path="new/x.py", old_text="", new_text="x = 1")])
    assert (tmp_path / "new/x.py").read_text() == "x = 1"
