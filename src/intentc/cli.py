"""Command line interface."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import Annotated, Any

import typer

from intentc import approval, manifest
from intentc.capture.install import executable_path, install_hooks, uninstall_hooks
from intentc.capture.sessions import (
    extracted_up_to,
    list_sessions,
    mark_extracted,
    read_events,
    session_path,
)
from intentc.compiler import compile_intent
from intentc.compiler import estimate_cost as estimate_compile_cost
from intentc.extract import conversation, estimate_cost
from intentc.extract import extract as extract_intents
from intentc.githook import install_git_hook, uninstall_git_hook
from intentc.llm import ClaudeCli, LLMError
from intentc.log import get_logger
from intentc.models import CheckStatus, IntentStatus, Receipt, Verdict, utc_now
from intentc.paths import INTENT_DIR, StoreError, find_root
from intentc.store import IntentStore
from intentc.verify import commit_label, exceptions, last_receipt, mark_stale, to_markdown
from intentc.verify import verify as run_verify

app = typer.Typer(
    help="The Intent Compiler: turn what you told the AI into checks it cannot edit.",
    no_args_is_help=True,
    add_completion=False,
)

JsonFlag = Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")]


def _print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))


@contextmanager
def _report_errors(as_json: bool, code: int = 1) -> Iterator[None]:
    """Turn expected failures into a short message, a log line and an exit code."""
    try:
        yield
    except (StoreError, LLMError, OSError) as exc:
        _log_error(exc)
        if as_json:
            _print_json({"error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code) from exc


def _log_error(exc: Exception) -> None:
    try:
        get_logger(find_root()).error("%s", exc)
    except (StoreError, OSError):
        pass  # No project, or no writable log. The error is still printed.


def _confirm_cost(tokens: int, limit: int, yes: bool) -> None:
    if tokens > limit and not yes:
        typer.confirm(f"This sends about {tokens:,} tokens. Continue?", abort=True, err=True)


def _version(show: bool) -> None:
    if show:
        typer.echo(f"intentc {installed_version('intentc')}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version.")
    ] = False,
) -> None:
    pass


@app.command()
def init(
    force: Annotated[
        bool, typer.Option("--force", help="Reset config to defaults. Keeps intents and checks.")
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Create the .intent/ folder in the current directory."""
    with _report_errors(as_json):
        store = IntentStore(Path.cwd())
        existed = store.dir.is_dir()
        written = [str(p.relative_to(store.root)) for p in store.init(force=force)]
        get_logger(store.root).info("init force=%s wrote=%s", force, written)
        if as_json:
            _print_json({"path": str(store.dir), "already_existed": existed, "written": written})
        elif not written:
            typer.echo(f"{INTENT_DIR}/ is already set up. Nothing changed.")
        else:
            typer.echo(f"Set up {store.dir} (wrote {', '.join(written)})")


@app.command("list")
def list_intents(
    status: Annotated[
        IntentStatus | None, typer.Option("--status", help="Only show this status.")
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """List intents."""
    with _report_errors(as_json):
        intents = IntentStore(find_root()).list_intents()
        if status is not None:
            intents = [i for i in intents if i.status == status]
        if as_json:
            _print_json([i.model_dump(mode="json") for i in intents])
        elif not intents:
            typer.echo("No intents found.")
        else:
            for i in intents:
                typer.echo(f"{i.id}  {i.status:<10}  {i.kind:<20}  {i.statement}")


@app.command()
def show(
    item_id: Annotated[str, typer.Argument(metavar="ID", help="INT-0001 or CHK-0001")],
    as_json: JsonFlag = False,
) -> None:
    """Show one intent or check."""
    with _report_errors(as_json):
        store = IntentStore(find_root())
        item = (
            store.load_check(item_id) if item_id.startswith("CHK-") else store.load_intent(item_id)
        )
        data = item.model_dump(mode="json")
        if as_json:
            _print_json(data)
        else:
            _print_fields(data)


def _print_fields(data: dict[str, Any], indent: str = "") -> None:
    for key, value in data.items():
        if isinstance(value, dict):
            typer.echo(f"{indent}{key}:")
            _print_fields(value, indent + "  ")
        else:
            text = ", ".join(value) if isinstance(value, list) else value
            typer.echo(f"{indent}{key}: {'-' if text in (None, '') else text}")


@app.command()
def install(
    git_hook: Annotated[
        bool, typer.Option("--git-hook", help="Also check approved files before each commit.")
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Add the recording and guard hooks to this project's Claude Code settings."""
    with _report_errors(as_json):
        root = find_root()
        path, changed = install_hooks(root)
        git_changed = install_git_hook(root, executable_path()) if git_hook else False
        if as_json:
            _print_json({"settings": str(path), "changed": changed, "git_changed": git_changed})
            return
        if changed:
            typer.echo(f"Added hooks to {path}\nThis file is personal: keep it out of git.")
        if git_changed:
            typer.echo("Added the git pre-commit hook.")
        if not changed and not git_changed:
            typer.echo("Hooks are already installed. Nothing changed.")


@app.command()
def uninstall(as_json: JsonFlag = False) -> None:
    """Remove intentc's hooks. Your other hooks and .intent/ are kept."""
    with _report_errors(as_json):
        root = find_root()
        path, changed = uninstall_hooks(root)
        git_changed = uninstall_git_hook(root)
        if as_json:
            _print_json({"settings": str(path), "changed": changed, "git_changed": git_changed})
        elif changed or git_changed:
            typer.echo("Removed intentc's hooks.")
        else:
            typer.echo("No intentc hooks found.")


@app.command()
def sessions(as_json: JsonFlag = False) -> None:
    """List recorded sessions."""
    with _report_errors(as_json):
        found = list_sessions(find_root())
        if as_json:
            _print_json(found)
        elif not found:
            typer.echo("No sessions recorded yet.")
        else:
            for s in found:
                typer.echo(
                    f"{s['session_id']}  {s['events']} events  last {s['last_event_at']}"
                    f"{'  (not extracted yet)' if s['pending'] else ''}"
                )


@app.command()
def extract(
    session: Annotated[
        str | None, typer.Option("--session", help="Search this whole session again.")
    ] = None,
    all_pending: Annotated[
        bool, typer.Option("--all-pending", help="Search everything new (the default).")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would be kept or dropped; save nothing.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Skip the cost question.")] = False,
    as_json: JsonFlag = False,
) -> None:
    """Find intents in recorded sessions and save them as proposed."""
    with _report_errors(as_json):
        if session and all_pending:
            raise StoreError("Use either --session or --all-pending, not both")
        root = find_root()
        store = IntentStore(root)
        config = store.load_config()
        if session:
            work = [(session_path(root, session), 0)]
        else:
            # Oldest first, so that later sessions supersede earlier ones.
            pending = [s["session_id"] for s in reversed(list_sessions(root)) if s["pending"]]
            work = [(p, extracted_up_to(p)) for p in (session_path(root, i) for i in pending)]

        loaded = [(path, first_new, read_events(path)) for path, first_new in work]
        cost = sum(estimate_cost(conversation(events), first) for _, first, events in loaded)
        _confirm_cost(cost, config.cost_warning_tokens, yes)

        report = []
        existing = store.list_intents()
        for path, first_new, events in loaded:
            result = extract_intents(
                ClaudeCli(config.model),
                conversation(events),
                existing,
                str(path.relative_to(root)),
                config.extraction.min_confidence,
                first_new,
            )
            existing += result.kept
            if not dry_run:
                for intent in result.kept:
                    store.save_intent(intent)
                mark_extracted(path, events)
            get_logger(root).info(
                "extract %s kept=%d dropped=%d dry_run=%s",
                path.stem,
                len(result.kept),
                len(result.dropped),
                dry_run,
            )
            report.append(
                {
                    "session_id": path.stem,
                    "kept": [i.model_dump(mode="json") for i in result.kept],
                    "dropped": [d._asdict() for d in result.dropped],
                }
            )
        if as_json:
            _print_json({"dry_run": dry_run, "sessions": report})
        else:
            _print_extraction(report, dry_run)


def _print_extraction(report: list[dict[str, Any]], dry_run: bool) -> None:
    if not report:
        typer.echo("Nothing new to extract.")
    for session in report:
        kept, dropped = session["kept"], session["dropped"]
        verb = "would be proposed" if dry_run else "proposed"
        typer.echo(f"{session['session_id']}: {len(kept)} {verb}, {len(dropped)} dropped")
        for i in kept:
            replaces = f"  (replaces {i['supersedes']})" if i["supersedes"] else ""
            typer.echo(f"  + {i['id']}  {i['kind']}  {i['statement']}{replaces}")
            typer.echo(f'      "{i["source"]["quote"]}"')
        for d in dropped if dry_run else []:
            typer.echo(f"  - {d['statement']}\n      {d['reason']}")


@app.command()
def reject(
    intent_id: Annotated[str, typer.Argument(metavar="ID")],
    reason: Annotated[str, typer.Option("--reason", help="Why it is wrong.")] = "",
    as_json: JsonFlag = False,
) -> None:
    """Reject a proposed intent."""
    with _report_errors(as_json):
        store = IntentStore(find_root())
        intent = store.load_intent(intent_id)
        if intent.status != IntentStatus.PROPOSED:
            raise StoreError(
                f"{intent_id} is {intent.status}; only proposed intents can be rejected"
            )
        intent.status = IntentStatus.REJECTED
        intent.rejection_reason = reason
        intent.updated_at = utc_now()
        store.save_intent(intent)
        get_logger(store.root).info("reject %s", intent_id)
        if as_json:
            _print_json(intent.model_dump(mode="json"))
        else:
            typer.echo(f"Rejected {intent_id}")


@app.command("compile")
def compile_checks(
    ids: Annotated[list[str] | None, typer.Argument(metavar="[ID]...")] = None,
    all_approved: Annotated[
        bool, typer.Option("--all-approved", help="Every approved intent without a check.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Skip the cost question.")] = False,
    as_json: JsonFlag = False,
) -> None:
    """Generate a check for approved intents and save it as proposed."""
    with _report_errors(as_json):
        if bool(ids) == all_approved:
            raise StoreError("Give intent ids or --all-approved")
        root = find_root()
        store = IntentStore(root)
        config = store.load_config()
        if ids:
            intents = [store.load_intent(i) for i in dict.fromkeys(ids)]
        else:
            intents = [
                i
                for i in store.list_intents()
                if i.status == IntentStatus.APPROVED and not store.checks_for(i.id)
            ]
        for intent in intents:
            if intent.status != IntentStatus.APPROVED:
                raise StoreError(f"{intent.id} is {intent.status}; approve it first")
            # Otherwise an agent could swap an approved check for a new one.
            if any(c.status == CheckStatus.APPROVED for c in store.checks_for(intent.id)):
                raise StoreError(f"{intent.id} already has an approved check")
        cost = sum(estimate_compile_cost(root, i) for i in intents)
        _confirm_cost(cost, config.cost_warning_tokens, yes)

        checks = []
        for intent in intents:
            previous = store.checks_for(intent.id)
            check_id = previous[0].id if previous else store.next_check_id()
            check, content = compile_intent(ClaudeCli(config.model), root, intent, check_id)
            store.save_compiled(check, content)
            get_logger(root).info("compile %s %s %s", intent.id, check.id, check.status)
            checks.append(check)
            if not as_json:
                if check.status == CheckStatus.UNVERIFIABLE:
                    typer.echo(f"{intent.id}  unverifiable: {check.unverifiable_reason}")
                else:
                    typer.echo(f"{intent.id}  {check.id}  {check.type}  {check.path}")
                    typer.echo(f"      {check.explanation}")
                if check.first_result == Verdict.FAILED:
                    typer.echo(
                        "      Fails on your current code: a real violation or a wrong check."
                    )
        if as_json:
            _print_json([c.model_dump(mode="json") for c in checks])
        elif not checks:
            typer.echo("No approved intents without a check.")


@app.command()
def approve(
    intent_id: Annotated[str, typer.Argument(metavar="ID")],
    checks: Annotated[
        bool, typer.Option("--checks", help="Also review the intent's generated check.")
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Review and approve an intent. Only works for a human at a terminal."""
    with _report_errors(as_json):
        approval.require_human()
        store = IntentStore(find_root())
        approved = approval.approve(store, store.load_intent(intent_id), checks)
        _report_approved(store, approved, as_json)


@app.command()
def edit(
    intent_id: Annotated[str, typer.Argument(metavar="ID")], as_json: JsonFlag = False
) -> None:
    """Change an intent in $EDITOR. Editing an approved intent creates a new one."""
    with _report_errors(as_json):
        approval.require_human()
        store = IntentStore(find_root())
        approved = approval.edit(store, store.load_intent(intent_id))
        _report_approved(store, [approved] if approved else [], as_json)


def _report_approved(store: IntentStore, ids: list[str], as_json: bool) -> None:
    get_logger(store.root).info("approved %s", ids)
    if as_json:
        _print_json({"approved": ids})
    else:
        typer.echo(f"Approved {', '.join(ids)}" if ids else "Nothing approved.")


@app.command()
def verify(
    ci: Annotated[
        bool, typer.Option("--ci", help="Also apply the ci settings from config.yaml.")
    ] = False,
    integrity_only: Annotated[
        bool, typer.Option("--integrity-only", help="Only compare files with the manifest.")
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Run the approved checks and write a receipt. Never calls an LLM."""
    # 1 means that something needs a human, 2 that intentc itself could not do its work.
    with _report_errors(as_json, code=2):
        store = IntentStore(find_root())
        problems = manifest.find_problems(store)
        get_logger(store.root).info("integrity problems=%s", problems)
        if problems:
            if as_json:
                _print_json({"ok": False, "problems": problems})
            else:
                typer.echo("intentc: approved intents or checks were changed:", err=True)
                for name, problem in problems.items():
                    typer.echo(f"  {name}: {problem}", err=True)
                typer.echo(
                    "Restore them from git, or review them with `intentc approve`.", err=True
                )
            raise typer.Exit(1)
        if integrity_only:
            if as_json:
                _print_json({"ok": True, "problems": {}})
            else:
                typer.echo("Approved intents and checks are unchanged.")
            return

        config = store.load_config()
        receipt = run_verify(store)
        get_logger(store.root).info("verify %s", receipt.summary)
        bad = {Verdict.FAILED}
        if ci and config.ci.fail_on_unverified:
            bad.add(Verdict.UNVERIFIED)
        ok = not any(e.verdict in bad for e in receipt.entries)
        if as_json:
            _print_json({"ok": ok, "problems": {}, "receipt": receipt.model_dump(mode="json")})
        else:
            _print_receipt(receipt)
        if not ok:
            raise typer.Exit(1)


@app.command("receipt")
def show_receipt(
    last: Annotated[
        bool, typer.Option("--last", help="The most recent receipt (the default).")
    ] = False,
    pr: Annotated[bool, typer.Option("--pr", help="Print Markdown for a pull request.")] = False,
    as_json: JsonFlag = False,
) -> None:
    """Show the most recent receipt, and what became stale since."""
    with _report_errors(as_json):
        store = IntentStore(find_root())
        receipt = last_receipt(store)
        if receipt is None:
            raise StoreError("No receipt yet. Run `intentc verify` first.")
        receipt = mark_stale(store, receipt)
        if as_json:
            _print_json(receipt.model_dump(mode="json"))
        elif pr:
            typer.echo(to_markdown(receipt), nl=False)
        else:
            _print_receipt(receipt)


def _print_receipt(receipt: Receipt) -> None:
    lines = [f"{receipt.summary}  ({commit_label(receipt)})"]
    for e in exceptions(receipt):
        lines.append(f"  {e.verdict:<10}  {e.intent_id}  {e.statement}")
        if e.detail:
            lines.append(f"              {e.detail}")
    for c in receipt.intent_changes:
        lines.append(
            f"  changed     {c.old_id} -> {c.new_id}  {c.old_statement} -> {c.new_statement}"
        )
    typer.echo(approval.visible("\n".join(lines)))
