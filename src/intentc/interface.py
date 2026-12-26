"""Describe a project's public interface without showing its implementation."""

import ast
import os
import re
from collections.abc import Iterator
from pathlib import Path

from intentc.redact import redact

SKIP_DIRS = {
    ".git", ".intent", ".venv", "venv", "node_modules", "__pycache__",
    ".hypothesis", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "build", "dist",
}  # fmt: skip
TEST_FILE = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.py$|conftest\.py$)")


def files_in_scope(root: Path, scope: list[str]) -> list[Path]:
    """Python files matching the globs, without tests. All of them if nothing matches."""
    files = [p for p in _python_files(root) if not TEST_FILE.search(p.relative_to(root).as_posix())]
    patterns = [re.compile(_glob_to_regex(glob)) for glob in scope]
    matching = [
        p for p in files if any(r.fullmatch(p.relative_to(root).as_posix()) for r in patterns)
    ]
    # Scopes are guessed from a conversation, so they can name folders that do not exist.
    return matching or files


def _python_files(root: Path) -> list[Path]:
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found += [Path(folder, n) for n in names if n.endswith(".py")]
    return sorted(found)


def _glob_to_regex(glob: str) -> str:
    # Path.glob("src/**") lists only folders before Python 3.13.
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", glob.removeprefix("./"))
    special = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return "".join(special.get(part) or re.escape(part) for part in parts)


def summarize(root: Path, files: list[Path]) -> str:
    """Module names, signatures, type hints, docstrings and decorators. Never bodies."""
    return redact("\n\n".join(_module(root, path) for path in files))


def _module(root: Path, path: Path) -> str:
    relative = path.relative_to(root)
    header = f"# file {relative.as_posix()}, import as {_import_name(root, relative)}"
    try:
        tree = ast.parse(path.read_bytes())
    except (SyntaxError, ValueError):
        return f"{header}\n# (cannot be parsed)"
    return "\n".join([header, *_docstring(tree, ""), *_members(tree.body, "")])


def _import_name(root: Path, relative: Path) -> str:
    parts = list(relative.with_suffix("").parts)
    if parts[0] == "src" and len(parts) > 1 and not (root / "src" / "__init__.py").exists():
        parts = parts[1:]
    if parts[-1] == "__init__" and len(parts) > 1:
        parts = parts[:-1]
    return ".".join(parts)


def _docstring(
    node: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef, indent: str
) -> list[str]:
    text = ast.get_docstring(node)
    return [f"{indent}{text!r}"] if text else []


def _members(body: list[ast.stmt], indent: str) -> Iterator[str]:
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.name.startswith("_") and node.name != "__init__":
                continue
            yield from (f"{indent}@{ast.unparse(d)}" for d in node.decorator_list)
            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
            yield f"{indent}{prefix} {node.name}({ast.unparse(node.args)}){returns}: ..."
            yield from _docstring(node, indent + "    ")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            yield from (f"{indent}@{ast.unparse(d)}" for d in node.decorator_list)
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            yield f"{indent}class {node.name}({bases}):"
            yield from _docstring(node, indent + "    ")
            yield from _members(node.body, indent + "    ")
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if not node.target.id.startswith("_"):
                yield f"{indent}{node.target.id}: {ast.unparse(node.annotation)}"
        elif isinstance(node, ast.Assign):
            # The name and what it is made from ("app = FastAPI(...)"), not the value.
            made = (
                f"{ast.unparse(node.value.func)}(...)"
                if isinstance(node.value, ast.Call)
                else "..."
            )
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    yield f"{indent}{target.id} = {made}"
