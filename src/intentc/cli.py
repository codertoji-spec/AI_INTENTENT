"""Command line interface."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

import typer

from intentc import __version__
from intentc.log import get_logger
from intentc.models import IntentStatus
from intentc.store import INTENT_DIR, IntentStore, find_root
from intentc.yamlio import StoreError

app = typer.Typer(
    help="The Intent Compiler: turn what you told the AI into checks it cannot edit.",
    no_args_is_help=True,
    add_completion=False,
)

JsonFlag = Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")]


def _print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))


@contextmanager
def _report_errors(as_json: bool) -> Iterator[None]:
    """Turn expected failures into a short message, a log line and exit code 1."""
    try:
        yield
    except (StoreError, OSError) as exc:
        _log_error(exc)
        if as_json:
            _print_json({"error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


def _log_error(exc: Exception) -> None:
    try:
        get_logger(find_root()).error("%s", exc)
    except (StoreError, OSError):
        pass  # No project, or no writable log. The error is still printed.


def _version(show: bool) -> None:
    if show:
        typer.echo(f"intentc {__version__}")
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
