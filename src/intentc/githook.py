"""A git pre-commit hook that checks the manifest."""

import shlex
import subprocess
from pathlib import Path

from intentc.paths import INTENT_DIR, StoreError
from intentc.yamlio import atomic_write

MARK = "# Written by intentc"
ORIGINAL = "pre-commit.before-intentc"


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise StoreError("git was not found") from exc
    if done.returncode != 0:
        raise StoreError(f"{root} is not in a git repository")
    return done.stdout.strip()


def _hook_path(root: Path) -> Path:
    hooks = (root / _git(root, "rev-parse", "--git-path", "hooks")).resolve()
    inside = [
        (root / _git(root, "rev-parse", "--git-common-dir")).resolve(),
        Path(_git(root, "rev-parse", "--show-toplevel")).resolve(),
    ]
    if not any(hooks.is_relative_to(folder) for folder in inside):
        raise StoreError(f"Git hooks are shared with other projects ({hooks}); not changed")
    return hooks / "pre-commit"


def _is_ours(hook: Path) -> bool:
    return hook.exists() and MARK in hook.read_text("utf-8", "replace")


def install_git_hook(root: Path, executable: str) -> bool:
    """Return whether anything changed. An existing hook is kept and still runs."""
    hook = _hook_path(root)
    prefix = _git(root, "rev-parse", "--show-prefix") or "."
    script = f"""#!/bin/sh
{MARK}. It then runs {ORIGINAL}, if there is one.
if [ -d {shlex.quote(prefix)}/{INTENT_DIR} ]; then
    (cd {shlex.quote(prefix)} && {shlex.quote(executable)} verify --integrity-only) || exit 1
fi
original="$(dirname "$0")/{ORIGINAL}"
if [ -x "$original" ]; then exec "$original" "$@"; fi
"""
    if _is_ours(hook):
        if hook.read_text("utf-8") == script:
            return False
    elif hook.exists() or hook.is_symlink():
        if hook.with_name(ORIGINAL).exists():
            raise StoreError(f"{hook.with_name(ORIGINAL)} already exists; move it away first")
        hook.rename(hook.with_name(ORIGINAL))
    atomic_write(hook, script)
    hook.chmod(0o755)
    return True


def uninstall_git_hook(root: Path) -> bool:
    """Remove our hook and put back the one that was there before."""
    try:
        hook = _hook_path(root)
    except StoreError:
        return False  # no git, or a hooks folder that we never write to
    if not _is_ours(hook):
        return False
    hook.unlink()
    if (original := hook.with_name(ORIGINAL)).exists():
        original.rename(hook)
    return True
