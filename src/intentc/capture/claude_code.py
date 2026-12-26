"""Claude Code adapter: hook payloads and transcript files.

Payload fields: https://code.claude.com/docs/en/hooks
The transcript format is undocumented, so its parser skips whatever it does not know.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from intentc.capture.base import AgentAdapter
from intentc.models import Event, EventKind, Role, utc_now
from intentc.redact import redact

FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
MAX_TOOL_TEXT = 2000
# Lines written by Claude Code or a subagent, not by the user.
NOT_THE_USER = ("isMeta", "isSidechain", "isCompactSummary")


class ClaudeCodeAdapter(AgentAdapter):
    def parse_hook_payload(self, event: str, payload: dict[str, Any]) -> list[Event]:
        common = {"session_id": payload["session_id"], "timestamp": utc_now()}
        if event == "UserPromptSubmit" and not payload.get("agent_id"):
            return [_message(Role.USER, payload["prompt"], common)]
        if event == "Stop" and payload.get("last_assistant_message"):
            return [_message(Role.ASSISTANT, payload["last_assistant_message"], common)]
        if event == "PostToolUse":
            name = payload["tool_name"]
            return [
                _tool_call(name, payload.get("tool_input"), common),
                _tool_result(name, payload.get("tool_response"), common),
            ]
        return []

    def iter_transcript(self, path: Path) -> Iterator[Event]:
        index = 0
        tool_names: dict[str, str] = {}
        with path.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    events = _parse_line(json.loads(line), tool_names)
                except (ValueError, TypeError, KeyError, AttributeError, ValidationError):
                    continue
                for event in events:
                    event.index = index
                    index += 1
                    yield event


def _parse_line(entry: dict[str, Any], tool_names: dict[str, str]) -> list[Event]:
    role = entry.get("type")
    if role not in ("user", "assistant") or any(entry.get(flag) for flag in NOT_THE_USER):
        return []
    common = {"session_id": entry["sessionId"], "timestamp": entry.get("timestamp")}
    content = entry["message"]["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    events = []
    for block in content:
        kind = block.get("type")
        if kind == "text":
            events.append(_message(Role(role), block["text"], common))
        elif kind == "tool_use":
            tool_names[block["id"]] = block["name"]
            events.append(_tool_call(block["name"], block["input"], common))
        elif kind == "tool_result":
            name = tool_names.get(block["tool_use_id"])
            events.append(_tool_result(name, block.get("content"), common))
    return events


def _message(role: Role, text: str, common: dict[str, Any]) -> Event:
    kind = EventKind.USER_MESSAGE if role == Role.USER else EventKind.ASSISTANT_MESSAGE
    return Event(role=role, kind=kind, text=_valid_utf8(text), **common)


def _tool_call(name: str, tool_input: Any, common: dict[str, Any]) -> Event:
    files = []
    if name in FILE_TOOLS and isinstance(tool_input, dict):
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        files = [path] if path else []
    return Event(
        role=Role.ASSISTANT,
        kind=EventKind.TOOL_CALL,
        text=_tool_text(tool_input),
        tool_name=name,
        files_touched=files,
        **common,
    )


def _tool_result(name: str | None, result: Any, common: dict[str, Any]) -> Event:
    return Event(
        role=Role.TOOL,
        kind=EventKind.TOOL_RESULT,
        text=_tool_text(result),
        tool_name=name,
        **common,
    )


def _tool_text(value: Any) -> str:
    """Flatten tool data to short text. Redact first, so a cut never hides a secret's shape."""
    return redact(_valid_utf8(_flatten(value)))[:MAX_TOOL_TEXT]


def _flatten(value: Any) -> str:
    # Not json.dumps: escaped newlines and quotes would hide secrets from redaction.
    if isinstance(value, dict):
        return "\n".join(f"{key}: {_flatten(item)}" for key, item in value.items())
    if isinstance(value, list):
        return "\n".join(_flatten(item) for item in value)
    return "" if value is None else str(value)


def _valid_utf8(text: str) -> str:
    """Replace lone surrogates (half an emoji), which cannot be written to a file."""
    return text.encode("utf-8", "replace").decode("utf-8")
