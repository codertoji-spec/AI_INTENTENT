"""PreToolUse hook that keeps the coding agent away from intents and checks.

Reading commands as text cannot catch everything: a script can build a path at run time.
The manifest is what detects changes that get past this guard.
"""

import json
import os
import re
import shlex
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

from intentc.log import get_logger
from intentc.paths import INTENT_DIR, StoreError, find_root

READ_TOOLS = {"Read", "Grep", "Glob"}
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
PATH_KEYS = {"file_path", "notebook_path", "path"}
COMMAND_KEYS = {"command", "cmd", "script", "code"}
TEXT_KEYS = {"prompt", "description", "content", "message", "text", "query"}

HUMAN_ONLY = re.compile(
    r"\bintentc\b[^\n;|&]*\b(approve|reject|edit|uninstall|init)\b|\bxargs\b[^\n;|&]*\bintentc\b"
)
# The settings file holds this hook, so changing it would switch the guard off.
SETTINGS = re.compile(r"\.claude(?:/settings|/?(?:$|[\s;|&*]))|settings\.local\.json")
ENCODED = re.compile(r"\$'[^']*\\[xuU0-7]")
READ_COMMANDS = {"cat", "head", "tail", "grep", "ls", "less"}
READ_INTENTC = {"list", "show", "verify", "receipt", "sessions"}


def run_guard(stdin: BinaryIO) -> int:
    """Return the exit code: 2 blocks the tool call. Any failure blocks."""
    root = None
    try:
        try:
            root = find_root(Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()))
        except StoreError:
            pass  # still guard the default paths
        payload = json.loads(stdin.read())
        problem = find_problem(payload, _extra_paths(root))
    except Exception as exc:
        problem = f"the guard failed ({type(exc).__name__})"
    if problem is None:
        return 0
    print(f"Blocked by intentc: {problem}. Ask the human.", file=sys.stderr)
    if root is not None:
        try:
            get_logger(root).warning("guard blocked: %s", problem)
        except OSError:
            pass  # blocking matters more than logging
    return 2


def _extra_paths(root: Path | None) -> list[Path]:
    """protected_paths from the config, on top of the built-in ones."""
    if root is None or not (config := root / INTENT_DIR / "config.yaml").exists():
        return []
    from ruamel.yaml import YAML

    paths = (YAML(typ="safe").load(config) or {}).get("protected_paths") or []
    return [root / p for p in paths if not p.startswith(INTENT_DIR)]


def find_problem(payload: dict[str, Any], extra: list[Path]) -> str | None:
    """Why this tool call must be blocked, or None."""
    tool: str = payload["tool_name"]
    tool_input: dict[str, Any] = payload["tool_input"]
    cwd = Path(payload["cwd"])
    if not isinstance(tool_input, dict):
        raise TypeError("tool_input")
    if tool in READ_TOOLS:
        return None
    for key, value in _strings(tool_input):
        if tool in FILE_TOOLS:
            problem = _path_problem(value, cwd, extra) if key in PATH_KEYS else None
        elif key in COMMAND_KEYS:
            problem = _command_problem(value, cwd, extra)
        elif key not in TEXT_KEYS:
            problem = _path_problem(value, cwd, extra)
        else:
            problem = None
        if problem:
            return problem
    return None


def _strings(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, key)


def _path_problem(value: str, cwd: Path, extra: list[Path]) -> str | None:
    path = Path(value.removeprefix("file://"))
    if _protected(path, extra) or _protected(_resolve(cwd, path), extra):
        return f"{value} is protected"
    return None


def _resolve(cwd: Path, path: Path) -> Path:
    try:
        return (cwd / path.expanduser()).resolve()
    except (OSError, ValueError, RuntimeError):
        return path  # not a usable path, such as a long text


def _protected(path: Path, extra: list[Path]) -> bool:
    # casefold: on macOS and Windows .INTENT is the same folder.
    parts = [p.casefold() for p in path.parts]
    if INTENT_DIR in parts:
        return True
    if parts[-2:-1] == [".claude"] and re.fullmatch(r"settings.*\.json", parts[-1]):
        return True
    for other in extra:
        prefix = [p.casefold() for p in other.resolve().parts]
        if parts[: len(prefix)] == prefix:
            return True
    return False


def _command_problem(command: str, cwd: Path, extra: list[Path]) -> str | None:
    plain = re.sub(r"['\"\\]", "", command).casefold()  # .in''tent is .intent to a shell
    if match := HUMAN_ONLY.search(plain):
        return f"`intentc {match.group(1) or ''}`".replace(" `", "`") + " is for humans only"
    problem = _mention(command, plain, cwd, extra)
    return None if problem is None or _is_read_only(command) else problem


def _mention(command: str, plain: str, cwd: Path, extra: list[Path]) -> str | None:
    if INTENT_DIR in plain or INTENT_DIR in [p.casefold() for p in cwd.parts]:
        return f"{INTENT_DIR} is protected"
    if SETTINGS.search(plain):
        return "the Claude Code settings file is protected"
    if ENCODED.search(command):
        return f"an encoded string could hide {INTENT_DIR}, which is protected"
    # Unquoted wildcards and variables that a shell could expand to .intent, such as .int*
    unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", "", command).casefold()
    for part in re.split(r"[\s/;|&()<>=:,]+", unquoted):
        literal = re.split(r"[*?\[{$`]", part)[0]
        if literal != part and literal.startswith(".") and INTENT_DIR.startswith(literal):
            return f"{part} could mean {INTENT_DIR}, which is protected"
    for word in re.split(r"[\s;|&()<>=]+", re.sub(r"['\"\\]", "", command)):
        if word and _path_problem(word, cwd, extra):
            return f"{word} is protected"
    return None


def _is_read_only(command: str) -> bool:
    """True only for plain reading commands joined by pipes, && or ;"""
    if "\n" in command or "`" in command:
        return False
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return False
    segments: list[list[str]] = [[]]
    for word in words:
        if word in ("|", "||", "&&", ";"):
            segments.append([])
        elif set(word) <= set("();<>|&"):
            return False
        else:
            segments[-1].append(word)
    return all(_reads(segment) for segment in segments)


def _reads(words: list[str]) -> bool:
    if not words:
        return False
    if words[0] == "intentc":
        return len(words) > 1 and words[1] in READ_INTENTC
    if words[0] == "less":  # its options can write files and run commands
        return not any(w[0] in "-+" for w in words[1:] if w)
    return words[0] in READ_COMMANDS
