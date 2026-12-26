"""Entry point. The hooks run on every agent action, so they skip the slow CLI imports."""

import sys


def main() -> None:
    if sys.argv[1:2] == ["hook"]:
        from intentc.capture.hook import record_hook

        record_hook("".join(sys.argv[2:3]), sys.stdin.buffer)
        return
    if sys.argv[1:2] == ["guard"]:
        try:
            from intentc.guard import run_guard

            code = run_guard(sys.stdin.buffer)
        except BaseException:
            code = 2  # exit code 1 would let the tool call through
        sys.exit(code)
    from intentc.cli import app

    app()
