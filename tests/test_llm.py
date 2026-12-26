"""The claude CLI is replaced by a small script, so no test calls a real LLM."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from intentc.llm import ClaudeCli, LLMError, ask


class Reply(BaseModel):
    answer: int


def fake_claude(monkeypatch: pytest.MonkeyPatch, folder: Path, stdout: Any, code: int = 0) -> Path:
    log = folder / "calls.jsonl"
    text = stdout if isinstance(stdout, str) else json.dumps(stdout)
    script = folder / "claude"
    script.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"call = {{'args': sys.argv[1:], 'stdin': sys.stdin.read(), 'files': os.listdir()}}\n"
        f"open({str(log)!r}, 'a').write(json.dumps(call) + chr(10))\n"
        f"print({text!r})\nsys.exit({code})\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    return log


def test_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_claude(
        monkeypatch, tmp_path, {"is_error": False, "structured_output": {"answer": 4}}
    )
    assert ask(ClaudeCli("haiku"), "system", "héllo", Reply).answer == 4
    call = json.loads(log.read_text())
    args = call["args"]
    assert call["stdin"] == "héllo"
    assert call["files"] == []  # not run inside the user's project
    assert "--safe-mode" in args
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--model") + 1] == "haiku"
    assert json.loads(args[args.index("--json-schema") + 1])["required"] == ["answer"]


def test_not_logged_in_is_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reply = {"is_error": True, "subtype": "success", "result": "Not logged in"}
    log = fake_claude(monkeypatch, tmp_path, reply, code=1)
    with pytest.raises(LLMError, match="Not logged in"):
        ask(ClaudeCli(), "s", "p", Reply)
    assert len(log.read_text().splitlines()) == 1


@pytest.mark.parametrize("reply", [{"result": "sorry"}, {"structured_output": {"answer": "x"}}])
def test_unusable_replies_are_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: dict[str, Any]
) -> None:
    log = fake_claude(monkeypatch, tmp_path, reply)
    with pytest.raises(LLMError, match="3 attempts"):
        ask(ClaudeCli(), "s", "p", Reply)
    assert len(log.read_text().splitlines()) == 3


@pytest.mark.parametrize("stdout", ["", "Error: bad flag", "[]"])
def test_unreadable_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    fake_claude(monkeypatch, tmp_path, stdout, code=1)
    with pytest.raises(LLMError, match="exit 1"):
        ClaudeCli().complete("s", "p", {})


def test_missing_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(LLMError, match="Install Claude Code"):
        ClaudeCli().complete("s", "p", {})
