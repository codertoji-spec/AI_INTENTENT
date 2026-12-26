import json
from pathlib import Path

import pytest
from test_models_yaml import make_intent
from typer.testing import CliRunner

from intentc import __version__
from intentc.cli import app
from intentc.models import Check, CheckType
from intentc.store import IntentStore

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IntentStore:
    monkeypatch.chdir(tmp_path)
    store = IntentStore(tmp_path)
    store.init()
    store.save_intent(make_intent())
    store.save_intent(make_intent(id="INT-0002", status="approved", statement="Use SQLite."))
    store.save_check(Check(id="CHK-0001", intent_id="INT-0001", type=CheckType.PYTEST))
    return store


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_init(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    first = json.loads(runner.invoke(app, ["init", "--json"]).stdout)
    assert first["already_existed"] is False
    assert first["written"] == [".intent/config.yaml", ".intent/.gitignore"]
    assert "Nothing changed" in runner.invoke(app, ["init"]).stdout
    assert "config.yaml" in runner.invoke(app, ["init", "--force"]).stdout


def test_list(project: IntentStore) -> None:
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0
    assert "INT-0001" in result.stdout and "Use SQLite." in result.stdout

    filtered = runner.invoke(app, ["list", "--status", "approved", "--json"])
    assert [i["id"] for i in json.loads(filtered.stdout)] == ["INT-0002"]
    assert "No intents" in runner.invoke(app, ["list", "--status", "rejected"]).stdout
    assert runner.invoke(app, ["list", "--status", "nope"]).exit_code != 0


def test_show(project: IntentStore) -> None:
    assert "Never return emails." in runner.invoke(app, ["show", "INT-0001"]).stdout
    assert json.loads(runner.invoke(app, ["show", "CHK-0001", "--json"]).stdout)["type"] == "pytest"


def test_errors_are_short_logged_and_nonzero(project: IntentStore) -> None:
    result = runner.invoke(app, ["show", "INT-0099"])
    assert result.exit_code == 1
    assert result.stderr == "Error: INT-0099 not found\n"
    assert "INT-0099 not found" in (project.dir / "intentc.log").read_text()

    as_json = runner.invoke(app, ["show", "bogus", "--json"])
    assert as_json.exit_code == 1
    assert "Invalid id" in json.loads(as_json.stdout)["error"]


@pytest.mark.parametrize("args", [["list"], ["show", "INT-0001"]])
def test_without_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "intentc init" in result.stderr
