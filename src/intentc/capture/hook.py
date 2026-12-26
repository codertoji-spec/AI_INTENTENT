"""The capture hook. It must never disturb the coding session."""

import json
import os
from pathlib import Path
from typing import BinaryIO

from intentc.capture.claude_code import ClaudeCodeAdapter
from intentc.capture.sessions import append_events
from intentc.log import get_logger
from intentc.paths import find_root


def record_hook(event: str, stdin: BinaryIO) -> None:
    """Store one hook event. Fails open: errors are logged, never raised."""
    root = None
    try:
        # The session may have changed directory, so prefer the project folder.
        root = find_root(Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()))
        payload = json.loads(stdin.read())
        append_events(root, ClaudeCodeAdapter().parse_hook_payload(event, payload))
    except Exception as exc:
        if root is None:
            return  # not an intentc project, so there is no log to write to
        try:
            # Only the type: the message can contain unredacted input.
            get_logger(root).error("hook %r failed: %s", event, type(exc).__name__)
        except Exception:
            return
