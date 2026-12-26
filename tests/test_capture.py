import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from intentc.capture.claude_code import MAX_TOOL_TEXT, ClaudeCodeAdapter
from intentc.capture.hook import record_hook
from intentc.capture.sessions import read_events
from intentc.cli import app
from intentc.store import IntentStore

FIXTURES = Path(__file__).parent / "fixtures"
runner = CliRunner()
SECRET = "hunter2-very-secret"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    IntentStore(tmp_path).init()
    return tmp_path


def run_hook(*args: str, stdin: bytes) -> None:
    """Run the real command: exit code and output matter to Claude Code."""
    command = [sys.executable, "-c", "from intentc.main import main; main()", "hook", *args]
    result = subprocess.run(command, input=stdin, capture_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")


def send(event: str, **payload: object) -> None:
    run_hook(event, stdin=json.dumps({"session_id": "s1", **payload}).encode())


def test_sample_transcript_indexes_match_ground_truth() -> None:
    events = list(
        ClaudeCodeAdapter().iter_transcript(FIXTURES / "kit_examples/sample_transcript.jsonl")
    )
    assert [e.index for e in events] == list(range(8))
    assert "Use SQLite" in events[2].text
    assert "case-insensitive" in events[5].text and events[5].role == "assistant"


def test_transcript_with_tools() -> None:
    events = list(ClaudeCodeAdapter().iter_transcript(FIXTURES / "transcripts/tools.jsonl"))
    assert [(e.kind.value, e.tool_name) for e in events] == [
        ("user_message", None),
        ("assistant_message", None),
        ("tool_call", "Write"),
        ("tool_result", "Write"),
    ]
    assert events[2].files_touched == ["/p/src/users.py"]
    assert "File created" in events[3].text
    assert events[0].timestamp is not None


def test_malformed_transcript_is_tolerated() -> None:
    events = list(ClaudeCodeAdapter().iter_transcript(FIXTURES / "transcripts/malformed.jsonl"))
    assert [(e.index, e.text) for e in events] == [(0, "still read")]


def test_hooks_record_a_redacted_session(project: Path) -> None:
    send("UserPromptSubmit", prompt=f"Use SQLite \ud83d\nDB_PASSWORD={SECRET}")
    send(
        "PostToolUse",
        tool_name="Write",
        tool_input={
            "file_path": "/p/.env",
            "content": f"A=1\nDB_PASSWORD={SECRET}\n" + "x " * 9999,
        },
        tool_response={"nested": [{"text": f"API_TOKEN={SECRET}"}]},
    )
    send("Stop", last_assistant_message="Done.")
    send("UserPromptSubmit", prompt="written by an agent", agent_id="a1")
    send("SomethingNew")

    path = project / ".intent/sessions/s1.jsonl"
    assert SECRET not in path.read_text()
    assert path.stat().st_mode & 0o077 == 0
    events = read_events(path)
    assert [(e.index, e.kind.value) for e in events] == [
        (0, "user_message"),
        (1, "tool_call"),
        (2, "tool_result"),
        (3, "assistant_message"),
    ]
    assert events[1].files_touched == ["/p/.env"]
    assert len(events[1].text) == MAX_TOOL_TEXT

    listed = json.loads(runner.invoke(app, ["sessions", "--json"]).stdout)
    assert [(s["session_id"], s["events"]) for s in listed] == [("s1", 4)]
    assert "4 events" in runner.invoke(app, ["sessions"]).stdout


@pytest.mark.parametrize(
    "stdin",
    [b"", b"garbage", b"\xff\xfe", b"[]", b"{}", b'{"session_id": "../../evil", "prompt": "x"}'],
)
def test_bad_input_never_disturbs_the_session(project: Path, stdin: bytes) -> None:
    run_hook("UserPromptSubmit", stdin=stdin)
    assert not list((project / ".intent/sessions").iterdir())
    assert "failed" in (project / ".intent/intentc.log").read_text()


def test_log_never_contains_the_payload(project: Path) -> None:
    record_hook("UserPromptSubmit", io.BytesIO(json.dumps({"session_id": [SECRET]}).encode()))
    record_hook(
        "UserPromptSubmit", io.BytesIO(json.dumps({"session_id": "s", "prompt": [SECRET]}).encode())
    )
    assert SECRET not in (project / ".intent/intentc.log").read_text()


def test_hook_outside_a_project_or_without_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    run_hook(stdin=b"{}")
    run_hook("Stop", stdin=b"{}")
    assert not list(tmp_path.iterdir())


def test_project_dir_wins_over_cwd(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.chdir("/")
    send("UserPromptSubmit", prompt="hi")
    assert (project / ".intent/sessions/s1.jsonl").exists()


def test_damaged_session_lines_keep_numbering(tmp_path: Path) -> None:
    good = '{"session_id":"s","role":"user","kind":"user_message","text":"hi"}'
    path = tmp_path / "s.jsonl"
    path.write_text(f"{good}\nbroken\n{good}\n")
    assert [e.index for e in read_events(path)] == [0, 2]


USER_SETTINGS = {
    "model": "opus",
    "hooks": {
        "Notification": [],
        "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}],
    },
}


def test_install_and_uninstall_keep_user_settings(project: Path) -> None:
    path = project / ".claude/settings.local.json"
    path.parent.mkdir()
    original = json.dumps(USER_SETTINGS)
    path.write_text(original)

    assert json.loads(runner.invoke(app, ["install", "--json"]).stdout)["changed"] is True
    installed = json.loads(path.read_text())
    assert installed["model"] == "opus"
    assert installed["hooks"]["Stop"][0] == USER_SETTINGS["hooks"]["Stop"][0]  # type: ignore[index]
    assert len(installed["hooks"]["Stop"]) == 2
    assert {"UserPromptSubmit", "PostToolUse"} <= set(installed["hooks"])
    guard = installed["hooks"]["PreToolUse"][0]
    assert guard["hooks"][0]["onFailure"] == "block" and "matcher" not in guard
    assert path.with_name("settings.local.json.intentc-backup").read_text() == original

    assert "already installed" in runner.invoke(app, ["install"]).stdout
    assert json.loads(path.read_text()) == installed

    assert "Removed" in runner.invoke(app, ["uninstall"]).stdout
    assert json.loads(path.read_text()) == USER_SETTINGS
    assert "No intentc hooks" in runner.invoke(app, ["uninstall"]).stdout


def test_uninstall_keeps_a_user_hook_added_to_our_group(project: Path) -> None:
    runner.invoke(app, ["install"])
    path = project / ".claude/settings.local.json"
    settings = json.loads(path.read_text())
    mine = {"type": "command", "command": "mine"}
    settings["hooks"]["Stop"][0]["hooks"].append(mine)
    path.write_text(json.dumps(settings))
    runner.invoke(app, ["uninstall"])
    assert json.loads(path.read_text()) == {"hooks": {"Stop": [{"hooks": [mine]}]}}


@pytest.mark.parametrize("content", ["{broken", "[]", '{"hooks": []}', '{"hooks": {"Stop": [1]}}'])
def test_invalid_settings_are_left_alone(project: Path, content: str) -> None:
    path = project / ".claude/settings.local.json"
    path.parent.mkdir()
    path.write_text(content)
    result = runner.invoke(app, ["install"])
    assert result.exit_code == 1 and "left unchanged" in result.stderr
    assert path.read_text() == content
