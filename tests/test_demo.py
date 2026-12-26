"""The demo project and the benchmark patches keep working."""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from intentc.manifest import find_problems
from intentc.models import Verdict
from intentc.verify import verify

BENCH = Path(__file__).parent.parent / "bench"


def test_demo_project_passes_and_patches_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    spec = importlib.util.spec_from_file_location("project", BENCH / "project.py")
    assert spec and spec.loader
    project = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(project)
    store = project.build(tmp_path / "app")

    assert find_problems(store) == {}
    patches = sorted((BENCH / "patches").glob("*.patch"))
    assert len(patches) == 10
    for patch in patches:
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=store.root, check=True)

    if shutil.which("semgrep"):
        receipt = verify(store)
        assert {e.verdict for e in receipt.entries} == {Verdict.VERIFIED}
        assert [(c.old_id, c.new_id) for c in receipt.intent_changes] == [("INT-0001", "INT-0007")]
