"""Logging to .intent/intentc.log."""

import logging
from pathlib import Path

from intentc.paths import INTENT_DIR

LOG_NAME = "intentc.log"


def get_logger(root: Path) -> logging.Logger:
    """Return the intentc logger, writing to this project's log file."""
    logger = logging.getLogger("intentc")
    target = (root / INTENT_DIR / LOG_NAME).resolve()
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            if Path(handler.baseFilename) == target:
                return logger
            logger.removeHandler(handler)
            handler.close()
    new = logging.FileHandler(target, encoding="utf-8", delay=True)
    new.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(new)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger
