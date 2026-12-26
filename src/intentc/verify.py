"""Run approved checks and describe the result in a receipt."""

import hashlib
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from intentc.interface import files_in_scope
from intentc.models import (
    Check,
    CheckStatus,
    CheckType,
    IntentAtom,
    IntentChange,
    IntentStatus,
    Receipt,
    ReceiptEntry,
    Verdict,
)
from intentc.redact import redact
from intentc.runner import (
    CONFTEST,
    TIMEOUT_SECONDS,
    project_copy,
    project_python,
    pytest_command,
    run_in_copy,
    scan_semgrep,
)
from intentc.store import IntentStore
from intentc.yamlio import atomic_write


class Finding(NamedTuple):
    verdict: Verdict
    detail: str = ""


def verify(store: IntentStore) -> Receipt:
    """Run every approved check and save a receipt. Check the manifest before this."""
    all_intents = {i.id: i for i in store.list_intents()}
    intents = [i for i in all_intents.values() if i.status == IntentStatus.APPROVED]
    checks = {i.id: store.checks_for(i.id) for i in intents}
    approved = [c for cs in checks.values() for c in cs if c.status == CheckStatus.APPROVED]
    # Taken before the run, so that an edit made meanwhile shows up as stale.
    scopes = {i.id: scope_hash(store.root, i.scope) for i in intents}
    findings = _run_checks(store.root, approved)

    entries = []
    for intent in intents:
        finding = findings.get(intent.id) or _without_check(checks[intent.id])
        entries.append(
            ReceiptEntry(
                intent_id=intent.id,
                statement=intent.statement,
                verdict=finding.verdict,
                check_ids=[c.id for c in checks[intent.id] if c in approved],
                detail=redact(" ".join(finding.detail.split()))[:300],
                scope_hash=scopes[intent.id],
            )
        )
    sha, dirty = _git_state(store.root)
    receipt = Receipt(
        git_sha=sha,
        uncommitted_changes=dirty,
        entries=entries,
        intent_changes=_changes(all_intents, intents, last_receipt(store)),
    )
    receipt.summary = summarize_verdicts(receipt)
    _save(store, receipt)
    return receipt


def _without_check(checks: list[Check]) -> Finding:
    for check in checks:
        if check.status == CheckStatus.UNVERIFIABLE:
            return Finding(Verdict.UNVERIFIED, f"cannot be checked: {check.unverifiable_reason}")
    return Finding(Verdict.UNVERIFIED, "no approved check")


def _run_checks(root: Path, checks: list[Check]) -> dict[str, Finding]:
    if not checks:
        return {}
    rules = [c for c in checks if c.type == CheckType.SEMGREP]
    tests = [c for c in checks if c.type != CheckType.SEMGREP]
    findings = []
    with project_copy(root) as copy:
        for check in checks:
            assert check.path
            target = copy / check.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((root / check.path).read_bytes())
        # Semgrep first: tests may write files into the copy.
        if rules:
            findings.append(_run_rules(copy, rules))
        if tests:
            (copy / ".intent/checks/conftest.py").write_text(CONFTEST, encoding="utf-8")
            findings.append(_run_tests(project_python(root), copy, tests))
    return _worst(findings)


def _worst(results: list[dict[str, Finding]]) -> dict[str, Finding]:
    """One finding per intent. An intent with several checks needs all of them."""
    severity = [Verdict.VERIFIED, Verdict.UNVERIFIED, Verdict.FAILED]
    worst: dict[str, Finding] = {}
    for result in results:
        for intent_id, finding in result.items():
            old = worst.get(intent_id)
            if old is None or severity.index(finding.verdict) > severity.index(old.verdict):
                worst[intent_id] = finding
    return worst


def _run_rules(copy: Path, checks: list[Check]) -> dict[str, Finding]:
    report = scan_semgrep(copy, [copy / str(c.path) for c in checks])
    if isinstance(report, str):
        return {
            c.intent_id: Finding(Verdict.FAILED, f"the check could not run: {report}")
            for c in checks
        }
    # shortcut: when just one of several rules matches no files, it passes. Semgrep gives no
    # list per rule; run rules one by one if that matters more than speed.
    scanned = report["paths"]["scanned"]
    unread = sorted({str(e.get("path")) for e in report["errors"] if e.get("path")})
    findings = {}
    for check in checks:
        # Semgrep puts the rule's folder in front of its id.
        places = [
            f"{r['path']}:{r['start']['line']}"
            for r in report["results"]
            if r["check_id"].endswith(f"intent-{check.intent_id}")
        ]
        if places:
            finding = Finding(Verdict.FAILED, f"found in {', '.join(places)}")
        elif not scanned:
            finding = Finding(Verdict.UNVERIFIED, "Semgrep found no files to scan")
        elif unread:
            finding = Finding(Verdict.UNVERIFIED, f"Semgrep could not read {', '.join(unread)}")
        else:
            finding = Finding(Verdict.VERIFIED)
        findings[check.intent_id] = finding
    return findings


def _run_tests(python: str, copy: Path, checks: list[Check]) -> dict[str, Finding]:
    report = copy.parent / "junit.xml"
    command = pytest_command(python, copy, [copy / str(c.path) for c in checks])
    command += ["--continue-on-collection-errors", f"--junitxml={report}"]
    done = run_in_copy(command, copy, TIMEOUT_SECONDS * len(checks))
    results = read_junit(report) if report.exists() else {}
    # A check that gave no result must not look fine: its import may be broken.
    reason = "pytest took too long" if done is None else "the check could not run"
    return {
        c.intent_id: results.get(c.intent_id) or Finding(Verdict.FAILED, reason) for c in checks
    }


def read_junit(path: Path) -> dict[str, Finding]:
    """Results per intent, using the marker that conftest.py copies into the report."""
    results = []
    for case in ET.parse(path).getroot().iter("testcase"):
        name = case.get("name")
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            finding = Finding(Verdict.FAILED, f"{name} failed: {problem.get('message')}")
        elif case.find("skipped") is not None:
            finding = Finding(Verdict.UNVERIFIED, f"{name} was skipped")
        else:
            finding = Finding(Verdict.VERIFIED)
        for prop in case.iter("property"):
            if prop.get("name") == "intent":
                results.append({str(prop.get("value")): finding})
    return _worst(results)


def scope_hash(root: Path, scope: list[str]) -> str:
    digest = hashlib.sha256()
    for path in files_in_scope(root, scope):
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{path.relative_to(root).as_posix()}\0{content}\n".encode())
    return digest.hexdigest()


def _git_state(root: Path) -> tuple[str | None, bool]:
    """The current commit, and whether files outside .intent/ differ from it."""

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
        except FileNotFoundError:
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    sha = git("rev-parse", "HEAD")
    return sha, bool(sha and git("status", "--porcelain", "--", ".", ":(exclude).intent"))


def _changes(
    everything: dict[str, IntentAtom], approved: list[IntentAtom], last: Receipt | None
) -> list[IntentChange]:
    seen = {e.intent_id for e in last.entries} if last else set()
    return [
        IntentChange(
            old_id=i.supersedes,
            new_id=i.id,
            old_statement=everything[i.supersedes].statement,
            new_statement=i.statement,
        )
        for i in approved
        if i.supersedes in everything and i.id not in seen
    ]


# --- receipts ---

ICONS = {
    Verdict.FAILED: "❌",
    Verdict.STALE: "🕒",
    Verdict.UNVERIFIED: "⚠️",
    Verdict.VERIFIED: "✅",
}


def summarize_verdicts(receipt: Receipt) -> str:
    total = len(receipt.entries)
    parts = [f"{total} intent{'' if total == 1 else 's'}"]
    for verdict in (Verdict.VERIFIED, Verdict.FAILED, Verdict.STALE, Verdict.UNVERIFIED):
        if count := sum(e.verdict == verdict for e in receipt.entries):
            parts.append(f"{count} {verdict}")
    return " · ".join(parts)


def _save(store: IntentStore, receipt: Receipt) -> None:
    name = f"{receipt.created_at:%Y%m%dT%H%M%SZ}-{(receipt.git_sha or 'nogit')[:7]}"
    folder = store.dir / "receipts"
    atomic_write(folder / f"{name}.md", to_markdown(receipt))
    # The same receipt for `intentc receipt` and for finding intent changes.
    atomic_write(folder / f"{name}.json", receipt.model_dump_json(indent=2) + "\n")


def last_receipt(store: IntentStore) -> Receipt | None:
    for path in sorted((store.dir / "receipts").glob("*.json"), reverse=True):
        try:
            return Receipt.model_validate_json(path.read_bytes())
        except ValidationError:
            continue  # damaged, so use the one before
    return None


def mark_stale(store: IntentStore, receipt: Receipt) -> Receipt:
    """Mark results as stale if the code in scope changed after they were made."""
    intents = {i.id: i for i in store.list_intents()}
    for entry in receipt.entries:
        intent = intents.get(entry.intent_id)
        if entry.verdict == Verdict.UNVERIFIED or intent is None:
            continue
        if scope_hash(store.root, intent.scope) != entry.scope_hash:
            entry.detail = f"was {entry.verdict}, but the code changed since. Run `intentc verify`"
            entry.verdict = Verdict.STALE
    receipt.summary = summarize_verdicts(receipt)
    return receipt


def exceptions(receipt: Receipt) -> list[ReceiptEntry]:
    """What a human should look at, worst first."""
    order = list(ICONS)
    bad = [e for e in receipt.entries if e.verdict != Verdict.VERIFIED]
    return sorted(bad, key=lambda e: order.index(e.verdict))


def commit_label(receipt: Receipt) -> str:
    if receipt.git_sha is None:
        return "no git commit"
    dirty = " with uncommitted changes" if receipt.uncommitted_changes else ""
    return f"commit {receipt.git_sha[:7]}{dirty}"


def _escape(text: str) -> str:
    """Receipts are posted on pull requests, so text must not become markup or a mention."""
    text = " ".join(text.split())
    for char in "\\`*_[]|":
        text = text.replace(char, f"\\{char}")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace("@", "@\u200b")


def _code(text: str) -> str:
    return "`" + " ".join(text.replace("`", "'").split()) + "`"


def to_markdown(receipt: Receipt) -> str:
    lines = ["### intentc receipt", f"**{receipt.summary}**", ""]
    if bad := exceptions(receipt):
        lines.append("**Needs you**")
        for e in bad:
            lines.append(f'- {ICONS[e.verdict]} {e.intent_id} "{_escape(e.statement)}"')
            if e.detail:
                lines.append(f"  {_code(e.detail)}")
        lines.append("")
    if receipt.intent_changes:
        lines.append("**Intent changes**")
        for c in receipt.intent_changes:
            lines.append(
                f'- {c.old_id} → {c.new_id} "{_escape(c.old_statement)}" → '
                f'"{_escape(c.new_statement)}" (approved by human)'
            )
        lines.append("")
    if receipt.entries:
        lines += ["<details><summary>All intents</summary>", ""]
        lines += ["| Intent | Result | Checks |", "| --- | --- | --- |"]
        for e in receipt.entries:
            checks = ", ".join(e.check_ids) or "-"
            result = f"{ICONS[e.verdict]} {e.verdict}"
            lines.append(f"| {e.intent_id} {_escape(e.statement)} | {result} | {checks} |")
        lines += ["", "</details>", ""]
    lines.append(f"{commit_label(receipt)}, {receipt.created_at:%Y-%m-%d %H:%M} UTC")
    return "\n".join(lines) + "\n"
