"""What intentc needs from a coding agent integration."""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from intentc.models import Event


class AgentAdapter(ABC):
    @abstractmethod
    def parse_hook_payload(self, event: str, payload: dict[str, Any]) -> list[Event]:
        """Convert one hook call to events. Unknown hook events give an empty list."""

    @abstractmethod
    def iter_transcript(self, path: Path) -> Iterator[Event]:
        """Read a saved transcript, skipping lines that are not understood."""
