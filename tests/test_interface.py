from pathlib import Path

import pytest

from intentc.interface import files_in_scope, summarize

SOURCE = '''
"""Users API."""
import os
app = FastAPI(secret="BODY1")
LIMIT = "BODY2"
_private = 1

class User(Base):
    """A user."""
    name: str = "BODY3"
    kind = "BODY4"
    def __init__(self, name: str) -> None:
        self.x = "BODY5"
    def _hidden(self): return "BODY6"

@app.get("/users/{id}")
async def get_user(id: int, *, full: bool = False) -> User:
    """Return one user."""
    # BODY7
    def inner(): return "BODY8"
    return inner()

def _helper(): return "BODY9"
'''


def write(root: Path, *names: str, text: str = "") -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def test_summary_has_the_interface_and_no_bodies(tmp_path: Path) -> None:
    write(tmp_path, "src/api/users.py", text=SOURCE)
    text = summarize(tmp_path, files_in_scope(tmp_path, ["**"]))
    for expected in (
        "file src/api/users.py, import as api.users",
        "Users API.",
        "app = FastAPI(...)",
        "class User(Base):",
        "name: str",
        "def __init__(self, name: str) -> None: ...",
        "@app.get('/users/{id}')",
        "async def get_user(id: int, *, full: bool=False) -> User: ...",
        "Return one user.",
    ):
        assert expected in text
    for hidden in ("BODY", "_hidden", "_helper", "_private", "inner"):
        assert hidden not in text


def test_unparsable_file_is_named(tmp_path: Path) -> None:
    write(tmp_path, "bad.py", text="def (")
    assert "cannot be parsed" in summarize(tmp_path, files_in_scope(tmp_path, ["**"]))


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (["**"], ["main.py", "src/api/v1/a.py", "src/api/b.py", "src/c.py"]),
        (["src/api/**"], ["src/api/v1/a.py", "src/api/b.py"]),
        (["src/*.py"], ["src/c.py"]),
        (["**/a.py", "main.py"], ["main.py", "src/api/v1/a.py"]),
        (["missing/**"], ["main.py", "src/api/v1/a.py", "src/api/b.py", "src/c.py"]),
    ],
)
def test_scope(tmp_path: Path, scope: list[str], expected: list[str]) -> None:
    write(tmp_path, "main.py", "src/api/v1/a.py", "src/api/b.py", "src/c.py")
    write(tmp_path, "tests/x.py", "src/test_c.py", ".venv/lib/y.py", ".intent/checks/z.py")
    found = {p.relative_to(tmp_path).as_posix() for p in files_in_scope(tmp_path, scope)}
    assert found == set(expected)
