"""Decisions that only a human at a terminal can make."""

import os
import shlex
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import typer

from intentc import manifest
from intentc.models import Check, CheckStatus, IntentAtom, IntentStatus, utc_now
from intentc.paths import StoreError
from intentc.store import IntentStore
from intentc.yamlio import load_model, save_model


def require_human() -> None:
    if not (sys.stdin.isatty() and sys.stderr.isatty()) or os.environ.get("CLAUDECODE"):
        raise StoreError("Only a human can do this. Run it yourself in a terminal.")


def visible(text: str) -> str:
    """Make hidden characters visible, so they cannot disguise what is being approved."""
    return "".join(
        c
        if c in "\n\t" or unicodedata.category(c)[0] != "C"
        else c.encode("unicode_escape").decode()
        for c in text
    )


def approve(store: IntentStore, intent: IntentAtom, with_checks: bool) -> list[str]:
    """Show the intent, and its checks if wanted, and ask. Returns the approved ids."""
    problems = manifest.find_problems(store)
    intent_path = store.intent_path(intent.id)
    # Something changed behind our back can be approved again, after looking at it.
    is_open = intent.status == IntentStatus.PROPOSED or _name(store, intent_path) in problems
    if intent.status not in (IntentStatus.PROPOSED, IntentStatus.APPROVED):
        raise StoreError(f"{intent.id} is {intent.status} and cannot be approved")
    checks = [c for c in store.checks_for(intent.id) if _is_open(store, c, problems)]
    if not is_open and not with_checks:
        raise StoreError(f"{intent.id} is already approved. Use --checks to approve its check.")
    if with_checks and not checks:
        raise StoreError(f"{intent.id} has no check to approve. Run `intentc compile {intent.id}`.")

    approved = []
    _show_intent(store, intent)
    if is_open:
        if not _confirm(intent.id):
            return []
        approve_intent(store, intent)
        approved.append(intent.id)
    for check in checks if with_checks else []:
        content = _show_check(store, check)
        if _confirm(check.id):
            _approve_check(store, intent, check, content)
            approved.append(check.id)
    return approved


def approve_intent(store: IntentStore, intent: IntentAtom) -> None:
    """Save as approved. The intent it replaces becomes superseded, and its checks stale."""
    changed = []
    if intent.supersedes:
        old = store.load_intent(intent.supersedes)
        for check in store.checks_for(old.id):
            check.status = CheckStatus.STALE
            changed.append(store.save_check(check))
            if check.path and (store.root / check.path).exists():
                changed.append(store.root / check.path)
        old.status = IntentStatus.SUPERSEDED
        old.updated_at = utc_now()
        changed.append(store.save_intent(old))
    intent.status = IntentStatus.APPROVED
    intent.updated_at = utc_now()
    changed.append(store.save_intent(intent))
    manifest.record(store.root, {p: manifest.sha256(p.read_bytes()) for p in changed})


def _approve_check(store: IntentStore, intent: IntentAtom, check: Check, content: bytes) -> None:
    assert check.path
    check.status = CheckStatus.APPROVED
    # The hash of what was shown, in case the file changes while the human reads.
    check.hash = manifest.sha256(content)
    if check.id not in intent.checks:
        intent.checks = [*intent.checks, check.id]
    saved = [store.save_check(check), store.save_intent(intent)]
    hashes = {p: manifest.sha256(p.read_bytes()) for p in saved}
    manifest.record(store.root, {**hashes, store.root / check.path: check.hash})


def _name(store: IntentStore, path: Path) -> str:
    return path.relative_to(store.root).as_posix()


def _is_open(store: IntentStore, check: Check, problems: dict[str, str]) -> bool:
    if check.path is None or check.status == CheckStatus.STALE:
        return False
    files = {_name(store, store.check_path(check.id)), check.path}
    return check.status == CheckStatus.PROPOSED or bool(files & problems.keys())


def _echo(text: str) -> None:
    typer.echo(visible(text), err=True)


def _confirm(item_id: str) -> bool:
    # Not typer.confirm: it also prints to stdout, which --json needs clean.
    typer.echo(f"Approve {item_id}? [y/N]: ", err=True, nl=False)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def _show_intent(store: IntentStore, intent: IntentAtom) -> None:
    _echo(f"\n{intent.id} ({intent.kind})\n  {intent.statement}")
    _echo(f"  why:   {intent.rationale or '-'}\n  scope: {', '.join(intent.scope)}")
    _echo(f'  said:  "{intent.source.quote}" ({intent.source.speaker})')
    if intent.supersedes:
        old = store.load_intent(intent.supersedes)
        _echo(f"  replaces {old.id}: {old.statement}")


def _show_check(store: IntentStore, check: Check) -> bytes:
    assert check.path
    content = (store.root / check.path).read_bytes()
    _echo(f"\n{check.id} ({check.type}) {check.path}\n  {check.explanation}")
    if check.first_result:
        _echo(f"  result on your code when it was made: {check.first_result}")
    if manifest.sha256(content) != check.hash:
        _echo("  WARNING: this file was changed after it was generated.")
    _echo("-" * 60 + "\n" + content.decode("utf-8", "backslashreplace") + "\n" + "-" * 60)
    return content


def edit(store: IntentStore, intent: IntentAtom) -> str | None:
    """Edit in $EDITOR and approve. An approved intent is replaced, never rewritten."""
    if intent.status not in (IntentStatus.PROPOSED, IntentStatus.APPROVED):
        raise StoreError(f"{intent.id} is {intent.status} and cannot be edited")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{intent.id}.yaml"
        save_model(path, intent)
        editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi")
        if subprocess.run([*editor, str(path)]).returncode != 0:
            raise StoreError("The editor failed. Nothing was changed.")
        edited = load_model(path, IntentAtom)
    if edited == intent:
        return None
    if intent.status == IntentStatus.APPROVED:
        edited.id = store.next_intent_id()
        edited.supersedes = intent.id
        edited.checks = []
        edited.created_at = utc_now()
    elif edited.id != intent.id:
        raise StoreError("The id cannot be changed. Nothing was saved.")
    _show_intent(store, edited)
    if not _confirm(edited.id):
        return None
    approve_intent(store, edited)
    return edited.id
