"""Locating the .intent/ folder. Kept light: the capture hook imports it on every event."""

from pathlib import Path

INTENT_DIR = ".intent"


class StoreError(Exception):
    """A problem with files under .intent/ that the user should see."""


def find_root(start: Path | None = None) -> Path:
    """Return the nearest folder, from start upwards, that contains .intent/."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / INTENT_DIR).is_dir():
            return folder
    raise StoreError("No .intent/ folder found here or in any parent. Run `intentc init` first.")
