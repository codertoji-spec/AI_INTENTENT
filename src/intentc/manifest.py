"""manifest.lock: fingerprints of everything a human approved."""

import hashlib
import json
from pathlib import Path
from typing import Any

from intentc.models import CheckStatus, IntentStatus, utc_now
from intentc.paths import INTENT_DIR, StoreError
from intentc.runner import CONFTEST
from intentc.store import IntentStore
from intentc.yamlio import atomic_write

MANIFEST = "manifest.lock"
IGNORED = {".DS_Store", "__pycache__"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(root: Path) -> dict[str, dict[str, Any]]:
    path = root / INTENT_DIR / MANIFEST
    if not path.exists():
        return {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if all(isinstance(e["sha256"], str) for e in entries.values()):
            return dict(entries)
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    raise StoreError(f"{path} is damaged. Restore it from git.")


def record(root: Path, hashes: dict[Path, str]) -> None:
    """Add or update entries. Only call this after a human said yes."""
    entries = load(root)
    now = utc_now().isoformat()
    for path, digest in hashes.items():
        entries[path.relative_to(root).as_posix()] = {"sha256": digest, "approved_at": now}
    text = json.dumps(dict(sorted(entries.items())), indent=2) + "\n"
    atomic_write(root / INTENT_DIR / MANIFEST, text)


def find_problems(store: IntentStore) -> dict[str, str]:
    """Compare the files with the manifest. Maps each bad file to what is wrong."""
    root = store.root
    try:
        entries = load(root)
    except StoreError:
        return {f"{INTENT_DIR}/{MANIFEST}": "damaged"}
    problems = {}
    for name, entry in entries.items():
        path = root / name
        if not path.is_file():
            problems[name] = "approved file is missing"
        elif sha256(path.read_bytes()) != entry["sha256"]:
            problems[name] = "changed after it was approved"

    for name in sorted(_files(root, store.intents_dir) - entries.keys()):
        try:
            status = store.load_intent(Path(name).stem).status
        except StoreError:
            problems[name] = "unknown or unreadable file"
            continue
        if status not in (IntentStatus.PROPOSED, IntentStatus.REJECTED):
            problems[name] = f"marked {status} without human approval"

    unapproved = _files(root, store.checks_dir) - entries.keys()
    expected = set()
    for name in sorted(n for n in unapproved if Path(n).name.startswith("CHK-")):
        try:
            check = store.load_check(Path(name).stem)
        except StoreError:
            continue
        expected.add(name)
        if check.status in (CheckStatus.PROPOSED, CheckStatus.UNVERIFIABLE):
            expected.add(check.path or name)
        else:
            problems[name] = f"marked {check.status} without human approval"
    for name in sorted(unapproved - expected):
        # Any extra file here could change how the checks run.
        path = root / name
        if path != store.checks_dir / "conftest.py" or path.read_text("utf-8") != CONFTEST:
            problems[name] = "unknown or unreadable file"
    return problems


def _files(root: Path, folder: Path) -> set[str]:
    return {
        p.relative_to(root).as_posix()
        for p in folder.rglob("*")
        if (p.is_symlink() or not p.is_dir()) and not IGNORED & set(p.parts)
    }
