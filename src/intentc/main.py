"""Entry point. The hook runs on every agent action, so it skips the slow CLI imports."""

import sys


def main() -> None:
    if sys.argv[1:2] == ["hook"]:
        from intentc.capture.hook import record_hook

        record_hook("".join(sys.argv[2:3]), sys.stdin.buffer)
        return
    from intentc.cli import app

    app()
