"""Add and remove intentc's hooks in Claude Code settings."""

import copy
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from intentc.paths import StoreError
from intentc.yamlio import atomic_write

CAPTURE_EVENTS = ("UserPromptSubmit", "PostToolUse", "Stop")


def executable_path() -> str:
    # Absolute, because hooks may run with a PATH that lacks pipx's folder.
    return shutil.which("intentc") or str(Path(sys.argv[0]).resolve())


def install_hooks(root: Path) -> tuple[Path, bool]:
    """Return the settings file and whether it changed."""
    executable = executable_path()
    path, old = _read(root)
    new = _without_ours(old)
    hooks = new.setdefault("hooks", {})
    command = {"type": "command", "command": executable}
    # onFailure: without it, a guard that is missing or too slow would let everything through.
    guard = {**command, "args": ["guard"], "timeout": 15, "onFailure": "block"}
    hooks.setdefault("PreToolUse", []).append({"hooks": [guard]})
    for event in CAPTURE_EVENTS:
        handler = {**command, "args": ["hook", event], "timeout": 5}
        hooks.setdefault(event, []).append({"hooks": [handler]})
    return path, _write(path, old, new)


def uninstall_hooks(root: Path) -> tuple[Path, bool]:
    """Return the settings file and whether it changed."""
    path, old = _read(root)
    return path, _write(path, old, _without_ours(old))


def _read(root: Path) -> tuple[Path, dict[str, Any]]:
    # resolve() so that a symlinked settings file is updated, not replaced.
    path = (root / ".claude" / "settings.local.json").resolve()
    if not path.exists():
        return path, {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        _without_ours(settings)  # also checks the structure
    except (ValueError, TypeError, AttributeError) as exc:
        raise StoreError(f"{path} is not valid Claude Code settings; left unchanged") from exc
    return path, settings


def _is_ours(handler: dict[str, Any]) -> bool:
    name = Path(handler.get("command", "")).name
    return name in ("intentc", "intentc.exe") and handler.get("args", [])[:1] in (
        ["hook"],
        ["guard"],
    )


def _without_ours(settings: dict[str, Any]) -> dict[str, Any]:
    """Copy settings without our handlers, and without containers that this empties."""
    new = copy.deepcopy(settings)
    hooks = new.get("hooks", {})
    for event, groups in list(hooks.items()):
        kept = []
        for group in groups:
            theirs = [h for h in group.get("hooks", []) if not _is_ours(h)]
            if len(theirs) == len(group.get("hooks", [])):
                kept.append(group)
            elif theirs:
                kept.append(group | {"hooks": theirs})
        if kept or not groups:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks and settings.get("hooks"):
        del new["hooks"]
    return new


def _write(path: Path, old: dict[str, Any], new: dict[str, Any]) -> bool:
    if new == old:
        return False
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".intentc-backup"))
    atomic_write(path, json.dumps(new, indent=2, ensure_ascii=False) + "\n")
    return True
