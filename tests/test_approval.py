import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_models_yaml import make_intent
from typer.testing import CliRunner

from intentc import manifest
from intentc.approval import visible
from intentc.cli import app
from intentc.compiler import CONFTEST
from intentc.githook import ORIGINAL
from intentc.models import Check, CheckStatus, CheckType, IntentStatus
from intentc.store import IntentStore

MAIN = [sys.executable, "-c", "from intentc.main import main; main()"]
runner = CliRunner()
CONTENT = "def test_x():\n    pass  # \x1b[2K hidden\n"


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IntentStore:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    store = IntentStore(tmp_path)
    store.init()
    store.save_intent(make_intent())
    return store


def add_check(store: IntentStore) -> Path:
    check = Check(
        id="CHK-0001",
        intent_id="INT-0001",
        type=CheckType.PYTEST,
        path=".intent/checks/test_int_0001.py",
        hash=manifest.sha256(CONTENT.encode()),
    )
    store.save_compiled(check, CONTENT)
    return store.checks_dir / "test_int_0001.py"


def at_terminal(*args: str, answers: str, **env: str) -> tuple[int, str, str]:
    """Run with a real terminal for input and messages, like a human would."""
    main, side = os.openpty()
    try:
        os.write(main, answers.encode())
        process = subprocess.Popen(
            [*MAIN, *args],
            stdin=side,
            stderr=side,
            stdout=subprocess.PIPE,
            env={**os.environ, **env},
        )
        out, _ = process.communicate(timeout=60)
        os.set_blocking(main, False)
        shown = os.read(main, 1_000_000).decode()
    finally:
        os.close(main)
        os.close(side)
    return process.returncode, out.decode(), shown


def problems() -> dict[str, str]:
    result = runner.invoke(app, ["verify", "--integrity-only", "--json"])
    data = json.loads(result.stdout)
    assert result.exit_code == (0 if data["ok"] else 1)
    return dict(data["problems"])


def test_approve_intent_then_check(store: IntentStore) -> None:
    code, out, shown = at_terminal("approve", "INT-0001", answers="y\n")
    assert (code, out) == (0, "Approved INT-0001\n")
    assert "Never return emails." in shown
    assert store.load_intent("INT-0001").status == IntentStatus.APPROVED
    assert problems() == {}

    add_check(store)
    assert problems() == {}  # a proposed check is fine
    code, out, shown = at_terminal("approve", "INT-0001", "--checks", answers="y\n")
    assert (code, out) == (0, "Approved CHK-0001\n"), shown
    assert "def test_x():" in shown and "\\x1b[2K hidden" in shown
    assert store.load_check("CHK-0001").status == CheckStatus.APPROVED
    assert store.load_intent("INT-0001").checks == ["CHK-0001"]
    assert len(manifest.load(store.root)) == 3 and problems() == {}
    assert at_terminal("approve", "INT-0001", answers="y\n")[0] == 1


def test_no_means_no(store: IntentStore) -> None:
    assert at_terminal("approve", "INT-0001", answers="n\n")[1] == "Nothing approved.\n"
    assert at_terminal("approve", "INT-0001", answers="\n")[1] == "Nothing approved.\n"
    assert store.load_intent("INT-0001").status == IntentStatus.PROPOSED
    assert not (store.dir / "manifest.lock").exists()


@pytest.mark.parametrize("command", ["approve", "edit"])
def test_only_humans(store: IntentStore, command: str) -> None:
    piped = subprocess.run([*MAIN, command, "INT-0001"], input=b"y\n", capture_output=True)
    assert piped.returncode == 1 and b"Only a human" in piped.stderr
    code, _, shown = at_terminal(command, "INT-0001", answers="y\n", CLAUDECODE="1")
    assert code == 1 and "Only a human" in shown
    assert store.load_intent("INT-0001").status == IntentStatus.PROPOSED


def test_superseding(store: IntentStore) -> None:
    add_check(store)
    at_terminal("approve", "INT-0001", "--checks", answers="y\ny\n")
    new = make_intent(id="INT-0002", statement="Admins see emails.", supersedes="INT-0001")
    store.save_intent(new)
    _, _, shown = at_terminal("approve", "INT-0002", answers="y\n")
    assert "replaces INT-0001: Never return emails." in shown
    assert store.load_intent("INT-0001").status == IntentStatus.SUPERSEDED
    assert store.load_check("CHK-0001").status == CheckStatus.STALE
    assert problems() == {}


def test_tampering_is_found(store: IntentStore) -> None:
    path = add_check(store)
    at_terminal("approve", "INT-0001", "--checks", answers="y\ny\n")
    name = ".intent/checks/test_int_0001.py"

    path.write_text("def test_x(): pass\n")
    assert problems() == {name: "changed after it was approved"}
    # A human can look at the change and approve it.
    _, out, shown = at_terminal("approve", "INT-0001", "--checks", answers="y\n")
    assert out == "Approved CHK-0001\n" and "WARNING" in shown
    assert problems() == {}

    path.unlink()
    assert problems() == {name: "approved file is missing"}
    path.write_text("def test_x(): pass\n")

    store.save_intent(make_intent(id="INT-0005", status="approved"))
    (store.checks_dir / "sub").mkdir()
    for extra in ("test_extra.py", "conftest.py", "sub/pytest.ini"):
        (store.checks_dir / extra).write_text("x = 1")
    assert problems() == {
        ".intent/intents/INT-0005.yaml": "marked approved without human approval",
        ".intent/checks/conftest.py": "unknown or unreadable file",
        ".intent/checks/sub/pytest.ini": "unknown or unreadable file",
        ".intent/checks/test_extra.py": "unknown or unreadable file",
    }
    (store.checks_dir / "conftest.py").write_text(CONFTEST)
    assert ".intent/checks/conftest.py" not in problems()

    (store.dir / "manifest.lock").write_text("{}")
    assert name in problems()
    (store.dir / "manifest.lock").write_text("[]")
    assert runner.invoke(app, ["verify", "--integrity-only"]).exit_code == 1


def editor(tmp_path: Path, old: str, new: str) -> str:
    script = tmp_path / "editor.py"
    script.write_text(
        "import sys, pathlib\np = pathlib.Path(sys.argv[1])\n"
        f"p.write_text(p.read_text().replace({old!r}, {new!r}))\n"
    )
    return f"{sys.executable} {script}"


def test_edit(store: IntentStore, tmp_path: Path) -> None:
    env = {"VISUAL": "", "EDITOR": editor(tmp_path, "Never return", "Never show")}
    assert at_terminal("edit", "INT-0001", answers="n\n", **env)[1] == "Nothing approved.\n"
    assert store.load_intent("INT-0001").statement == "Never return emails."
    assert at_terminal("edit", "INT-0001", answers="y\n", **env)[1] == "Approved INT-0001\n"
    assert store.load_intent("INT-0001").statement == "Never show emails."

    # Nothing to replace this time, so nothing happens.
    assert at_terminal("edit", "INT-0001", answers="\n", **env)[1] == "Nothing approved.\n"

    # An approved intent keeps its history.
    env["EDITOR"] = editor(tmp_path, "emails", "phones")
    assert at_terminal("edit", "INT-0001", answers="y\n", **env)[1] == "Approved INT-0002\n"
    old, new = store.list_intents()
    assert (old.status, old.statement) == (IntentStatus.SUPERSEDED, "Never show emails.")
    assert (new.supersedes, new.statement) == ("INT-0001", "Never show phones.")
    assert problems() == {}

    env["EDITOR"] = "false"
    assert at_terminal("edit", "INT-0002", answers="y\n", **env)[0] == 1


def test_visible() -> None:
    assert visible("a\tb\né 😀") == "a\tb\né 😀"
    assert visible("a\rb\x1b[2K\u202e\u200b") == "a\\rb\\x1b[2K\\u202e\\u200b"


# --- git hook ---


def git(*args: str) -> subprocess.CompletedProcess[str]:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(["git", *identity, *args], capture_output=True, text=True)


@pytest.fixture
def repo(store: IntentStore, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> IntentStore:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git("init", "-q")
    launcher = tmp_path / "bin dir" / "intentc"
    launcher.parent.mkdir()
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" -c "{MAIN[2]}" "$@"\n')
    launcher.chmod(0o755)
    monkeypatch.setenv("PATH", f"{launcher.parent}{os.pathsep}{os.environ['PATH']}")
    return store


def test_git_hook_blocks_tampering_and_chains(repo: IntentStore) -> None:
    hook = repo.root / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    original = "#!/bin/sh\necho ran >> hook-ran.txt\n"
    hook.write_text(original)
    hook.chmod(0o755)
    assert "pre-commit" in runner.invoke(app, ["install", "--git-hook"]).stdout
    assert "Nothing changed" in runner.invoke(app, ["install", "--git-hook"]).stdout

    git("add", ".intent")
    assert git("commit", "-m", "ok").returncode == 0
    assert (repo.root / "hook-ran.txt").exists()

    repo.save_intent(make_intent(id="INT-0002", status="approved"))
    blocked = git("commit", "--allow-empty", "-m", "bad")
    assert blocked.returncode != 0 and "INT-0002.yaml" in blocked.stderr

    assert "Removed" in runner.invoke(app, ["uninstall"]).stdout
    assert hook.read_text() == original and not hook.with_name(ORIGINAL).exists()
    assert "No intentc hooks" in runner.invoke(app, ["uninstall"]).stdout


def test_git_hook_refuses_shared_hooks_and_no_repo(
    repo: IntentStore, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = tmp_path_factory.mktemp("shared")
    git("config", "core.hooksPath", str(shared))
    result = runner.invoke(app, ["install", "--git-hook"])
    assert result.exit_code == 1 and "shared with other projects" in result.stderr
    assert not list(shared.iterdir())

    plain = tmp_path_factory.mktemp("plain")
    monkeypatch.chdir(plain)
    IntentStore(plain).init()
    assert "not in a git repository" in runner.invoke(app, ["install", "--git-hook"]).stderr
