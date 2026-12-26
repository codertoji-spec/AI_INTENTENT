"""Run checks against a temporary copy of the project."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Any, NamedTuple

from intentc.interface import SKIP_DIRS
from intentc.paths import StoreError

TIMEOUT_SECONDS = 120
SECRET_NAME = re.compile("KEY|TOKEN|SECRET|PASSW|CREDENTIAL", re.IGNORECASE)
CONFTEST = '''\
"""Written by intentc."""


def pytest_configure(config):
    config.addinivalue_line("markers", "intent(id): the intent that a check verifies")


def pytest_collection_modifyitems(items):
    for item in items:
        for marker in item.iter_markers("intent"):
            item.user_properties.append(("intent", marker.args[0]))
'''


class Outcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"  # the check ran and found a violation
    ERROR = "error"  # the check could not run, which proves nothing


class Run(NamedTuple):
    outcome: Outcome
    detail: str = ""


@contextmanager
def project_copy(root: Path) -> Iterator[Path]:
    """Copy the project, so that generated code cannot change the real files."""
    with tempfile.TemporaryDirectory(prefix="intentc-") as folder:
        copy = Path(folder).resolve() / "project"
        ignore = shutil.ignore_patterns(*SKIP_DIRS, ".env", ".env.*")
        shutil.copytree(root, copy, ignore=ignore, symlinks=True)
        yield copy


def project_python(root: Path) -> str:
    """The interpreter that has the project's dependencies."""
    environments = [root / ".venv", root / "venv"]
    if active := os.environ.get("VIRTUAL_ENV"):
        environments.append(Path(active))
    candidates = [env / "bin" / "python" for env in environments]
    python = next((str(p) for p in candidates if p.exists()), None) or shutil.which("python3")
    if python is None:
        raise StoreError("No Python found to run checks with")
    probe = subprocess.run([python, "-c", "import pytest, hypothesis"], capture_output=True)
    if probe.returncode != 0:
        raise StoreError(f"Checks need pytest and hypothesis. Install them for {python}")
    return python


def pytest_command(python: str, copy: Path, tests: list[Path]) -> list[str]:
    command = [python, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"]
    # The project's own pytest options (coverage, parallel runs) do not apply to checks.
    return [*command, "-c", os.devnull, "--rootdir", str(copy), *map(str, tests)]


def run_pytest(python: str, copy: Path, test: Path, collect_only: bool = False) -> Run:
    """Run one test file that is inside the copy."""
    command = pytest_command(python, copy, [test])
    if collect_only:
        command.append("--collect-only")
    done = run_in_copy(command, copy)
    if done is None:
        return Run(Outcome.ERROR, f"took longer than {TIMEOUT_SECONDS} seconds")
    # Only pytest's error lines: the rest can quote the implementation.
    errors = re.findall(r"^E\s+(.*)", done.stdout, re.MULTILINE)
    detail = "\n".join(errors)[:500] or f"pytest exit code {done.returncode}"
    outcomes = {0: Outcome.PASSED, 1: Outcome.FAILED}
    return Run(outcomes.get(done.returncode, Outcome.ERROR), detail)


def validate_semgrep(rule: Path, copy: Path) -> Run:
    done = run_in_copy([*_semgrep(), "--validate", "--config", str(rule)], copy)
    if done is not None and done.returncode == 0:
        return Run(Outcome.PASSED)
    return Run(Outcome.ERROR, done.stderr.strip()[-500:] if done else "timed out")


def scan_semgrep(copy: Path, rules: list[Path]) -> dict[str, Any] | str:
    """Return Semgrep's JSON report, or why there is none."""
    configs = [arg for rule in rules for arg in ("--config", str(rule))]
    # Without --project-root, a git repository around the copy changes what paths.include means.
    options = ["--json", "--project-root", ".", "--exclude", ".intent"]
    done = run_in_copy([*_semgrep(), *options, *configs, "."], copy)
    if done is None:
        return "timed out"
    if done.returncode != 0:
        return done.stderr.strip()[-500:]
    report: dict[str, Any] = json.loads(done.stdout)
    return report


def run_semgrep(copy: Path, rule: Path) -> Run:
    report = scan_semgrep(copy, [rule])
    if isinstance(report, str):
        return Run(Outcome.ERROR, report)
    found = [f"{r['path']}:{r['start']['line']}" for r in report["results"]]
    return Run(Outcome.FAILED, ", ".join(found)[:500]) if found else Run(Outcome.PASSED)


def _semgrep() -> list[str]:
    executable = shutil.which("semgrep")
    if executable is None:
        raise StoreError("This check needs Semgrep. Install it with `uv tool install semgrep`")
    return [executable, "scan", "--metrics=off", "--disable-version-check"]


def run_in_copy(
    command: list[str], copy: Path, timeout: int = TIMEOUT_SECONDS
) -> subprocess.CompletedProcess[str] | None:
    """Run in the copy. None means it timed out."""
    env = {k: v for k, v in os.environ.items() if not SECRET_NAME.search(k)}
    # First on the path, so that an editable install cannot load the real project instead.
    env["PYTHONPATH"] = os.pathsep.join([str(copy / "src"), str(copy)])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        return subprocess.run(
            command,
            cwd=copy,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None
