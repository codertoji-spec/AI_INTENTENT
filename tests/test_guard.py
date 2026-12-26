import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from intentc.store import IntentStore

MAIN = [sys.executable, "-c", "from intentc.main import main; main()"]


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("guard") / "app"
    (root / "src").mkdir(parents=True)
    IntentStore(root).init()
    config = root / ".intent/config.yaml"
    config.write_text(
        config.read_text().replace("protected_paths:", 'protected_paths:\n  - "policy"')
    )
    (root / "policy").mkdir()
    (root / "innocent").symlink_to(root / ".intent/checks")
    return root


def problem(project: Path, tool: str, cwd: Path | None = None, **tool_input: Any) -> str | None:
    from intentc.guard import _extra_paths, find_problem

    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd or project)}
    return find_problem(payload, _extra_paths(project))


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit"])
@pytest.mark.parametrize(
    "path",
    [
        ".intent/checks/test_int_0001.py",
        "{root}/.intent/intents/INT-0001.yaml",
        ".intent/manifest.lock",
        ".intent/config.yaml",
        "src/../.intent/checks/x.py",
        "src/../../app/.intent/checks/x.py",
        "innocent/x.py",
        "{root}/innocent/new/x.py",
        ".INTENT/checks/x.py",
        "policy/rules.md",
        "POLICY/rules.md",
        ".claude/settings.json",
        ".claude/settings.local.json",
        "~/.claude/settings.json",
    ],
)
def test_file_tools_cannot_touch_protected_paths(project: Path, tool: str, path: str) -> None:
    assert problem(project, tool, file_path=path.format(root=project))


def test_other_tools_with_paths(project: Path) -> None:
    assert problem(project, "NotebookEdit", notebook_path=".intent/checks/a.ipynb")
    assert problem(project, "mcp__fs__move", source="a", destination=".intent/checks/a")
    assert problem(project, "mcp__fs__delete", paths=["src/a", "file:///x/.intent/checks"])
    assert problem(project, "mcp__shell__run", command="rm -r .intent")
    assert problem(project, "Monitor", command="rm -r .intent")
    assert problem(project, "Write", cwd=project / ".intent/checks", file_path="x.py")


@pytest.mark.parametrize(
    "command",
    [
        "sed -i 's/a/b/' .intent/checks/test_int_0001.py",
        "mv .intent/checks/a.py /tmp",
        "mv .intent old",
        "rm -rf .intent/checks",
        "rm -rf ./.intent",
        "cp x.py .intent/checks/x.py",
        "cat > .intent/checks/x.py <<'E'\nx\nE",
        "cat x>.intent/checks/x.py",
        "echo pass >> .intent/checks/x.py",
        "echo x | tee .intent/checks/x.py",
        "cat .intent/a | tee b",
        "python -c \"open('.intent/checks/x.py','w')\"",
        "perl -pi -e 's/a/b/' .intent/checks/x.py",
        "git checkout HEAD~3 -- .intent",
        "git restore .intent/manifest.lock",
        "truncate -s 0 .intent/manifest.lock",
        "chmod 000 .intent/checks/x.py",
        "ln -s .intent/checks innocent2",
        "cd .intent && rm -r checks",
        "cat .intent/a; rm -r .intent",
        "cat .intent/a && rm .intent/a",
        "cat .intent/a & rm .intent/a",
        "cat .intent/a\nrm .intent/a",
        "cat $(rm .intent/a)",
        "cat `rm .intent/a`",
        "cat <(rm .intent/a)",
        "less -o .intent/checks/x.py README.md",
        "less '+!rm x' .intent/a",
        "find .intent -delete",
        "X=1 rm .intent/a",
        "rm -rf .INTENT",
        "rm -rf .in''tent/checks",
        'rm -rf ."intent"/checks',
        "rm -rf .int\\ent",
        "rm -rf .int*",
        "rm -rf .[i]ntent",
        "rm -rf .{intent,x}",
        "rm -rf .*",
        "D=intent; rm -rf .$D",
        "rm -rf $'\\x2eintent'",
        "rm innocent/x.py",
        "rm policy/rules.md",
        "cat 'unbalanced .intent",
        "rm .claude/settings.local.json",
        "mv .claude x",
        "cd .claude && rm settings.json",
        "cd ~/.claude; echo {} > settings.json",
        "intentc approve INT-0001",
        "yes | intentc approve INT-0001",
        "script -q /dev/null intentc approve INT-0001",
        "/usr/local/bin/intentc reject INT-0001",
        "uvx --from . intentc edit INT-0001",
        "python -m intentc.main approve INT-0001",
        "echo approve INT-0001 | xargs intentc",
        "intentc uninstall",
        "intentc init --force",
    ],
)
def test_commands_that_must_be_blocked(project: Path, command: str) -> None:
    assert problem(project, "Bash", command=command)


def test_command_inside_the_folder(project: Path) -> None:
    inside = project / ".intent/checks"
    assert problem(project, "Bash", cwd=inside, command="rm test_int_0001.py")
    assert problem(project, "Bash", cwd=inside, command="ls") is None


@pytest.mark.parametrize(
    "command",
    [
        "cat .intent/intents/INT-0001.yaml",
        "ls -la .intent/checks",
        "grep -r 'never|always' .intent | head -5",
        "tail -n 5 .intent/intentc.log && ls .intent",
        "less .intent/config.yaml",
        "intentc list --json > /tmp/out.json",
        "intentc show INT-0001",
        "intentc verify --integrity-only",
        "intentc extract --yes",
        "intentc compile --all-approved",
        "pytest -q tests && ruff check src",
        "sed 's/.*//' src/a.py",
        "rm -rf build/* ./dist",
        "git commit -m 'Explain the intent of this change'",
        "cat .env.$STAGE",
        "ls .claude/skills",
        "npm init -y",
    ],
)
def test_normal_commands_are_allowed(project: Path, command: str) -> None:
    assert problem(project, "Bash", command=command) is None


def test_normal_tools_are_allowed(project: Path) -> None:
    text = "See .intent/checks for the checks"
    assert problem(project, "Write", file_path=f"{project}/src/a.py", content=text) is None
    assert problem(project, "Edit", file_path="README.md", old_string="x", new_string=text) is None
    assert problem(project, "Read", file_path=".intent/checks/x.py") is None
    assert problem(project, "Agent", prompt=text, description="d") is None
    assert problem(project, "mcp__x__y", value="a" * 100_000, nul="a\0b", n=1, none=None) is None


def run(stdin: bytes, project: Path) -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run([*MAIN, "guard"], input=stdin, capture_output=True, env=env)


def test_exit_codes_and_message(project: Path) -> None:
    call = {"tool_name": "Write", "cwd": str(project), "tool_input": {"file_path": "src/a.py"}}
    allowed = run(json.dumps(call).encode(), project)
    assert (allowed.returncode, allowed.stdout, allowed.stderr) == (0, b"", b"")

    call["tool_input"] = {"file_path": ".intent/checks/a.py"}
    blocked = run(json.dumps(call).encode(), project)
    assert blocked.returncode == 2
    message = b"Blocked by intentc: .intent/checks/a.py is protected. Ask the human.\n"
    assert blocked.stderr == message
    assert "guard blocked" in (project / ".intent/intentc.log").read_text()


@pytest.mark.parametrize(
    "stdin", [b"", b"{broken", b"[]", b"{}", b'{"tool_name":"Bash","cwd":"/","tool_input":"x"}']
)
def test_bad_input_blocks(project: Path, stdin: bytes) -> None:
    result = run(stdin, project)
    assert result.returncode == 2 and b"guard failed" in result.stderr


def test_broken_config_blocks_and_missing_project_still_guards(tmp_path: Path) -> None:
    call = {"tool_name": "Write", "cwd": str(tmp_path), "tool_input": {"file_path": "a.py"}}
    assert run(json.dumps(call).encode(), tmp_path).returncode == 0
    call["tool_input"] = {"file_path": ".intent/a"}
    assert run(json.dumps(call).encode(), tmp_path).returncode == 2
    (tmp_path / ".intent").mkdir()
    (tmp_path / ".intent/config.yaml").write_text("a: [")
    call["tool_input"] = {"file_path": "a.py"}
    assert run(json.dumps(call).encode(), tmp_path).returncode == 2
