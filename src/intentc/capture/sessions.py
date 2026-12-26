"""Session files: one JSON event per line in .intent/sessions/<id>.jsonl."""

import os
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from intentc.models import Event
from intentc.paths import INTENT_DIR, StoreError

SAFE_ID = r"[A-Za-z0-9_-]+"


def _sessions_dir(root: Path) -> Path:
    return root / INTENT_DIR / "sessions"


def append_events(root: Path, events: list[Event]) -> None:
    if not events:
        return
    session_id = events[0].session_id
    if not re.fullmatch(SAFE_ID, session_id):
        raise ValueError("unsafe session id")
    folder = _sessions_dir(root)
    folder.mkdir(exist_ok=True)
    data = "".join(e.model_dump_json(exclude={"index"}) + "\n" for e in events).encode()
    # Hooks can run in parallel: a single O_APPEND write keeps their lines whole.
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    handle = os.open(folder / f"{session_id}.jsonl", flags, 0o600)
    try:
        os.write(handle, data)
    finally:
        os.close(handle)


def read_events(path: Path) -> list[Event]:
    """Read a session. index is the line number; damaged lines are skipped."""
    events = []
    for index, line in enumerate(path.read_text(encoding="utf-8", errors="replace").split("\n")):
        try:
            event = Event.model_validate_json(line)
        except ValidationError:
            continue
        event.index = index
        events.append(event)
    return events


def session_path(root: Path, session_id: str) -> Path:
    path = _sessions_dir(root) / f"{session_id}.jsonl"
    if not re.fullmatch(SAFE_ID, session_id) or not path.exists():
        raise StoreError(f"Session {session_id!r} not found")
    return path


def extracted_up_to(path: Path) -> int:
    """How many lines of the session were already searched for intents."""
    marker = path.with_suffix(".extracted")
    return int(marker.read_text()) if marker.exists() else 0


def mark_extracted(path: Path, events: list[Event]) -> None:
    """Remember the position, because a session can continue afterwards."""
    if events:
        path.with_suffix(".extracted").write_text(str(events[-1].index + 1))


def list_sessions(root: Path) -> list[dict[str, Any]]:
    """Summaries, most recent first."""
    paths = sorted(
        _sessions_dir(root).glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    found = []
    for path in paths:
        events = read_events(path)
        times = [e.timestamp.isoformat() for e in events if e.timestamp]
        found.append(
            {
                "session_id": path.stem,
                "events": len(events),
                "started_at": times[0] if times else None,
                "last_event_at": times[-1] if times else None,
                "pending": bool(events) and events[-1].index >= extracted_up_to(path),
            }
        )
    return found
