"""Local logging setup.

Logs are written to a rotating file under the per-user application data folder.
A console handler is attached only when a real stderr stream exists (pythonw
launches have ``sys.stderr is None``).  Nothing is ever sent off the machine.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from ai_colorist.utils.config import LOG_FILE_NAME, default_log_dir

_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_MAX_BYTES = 1_000_000
_BACKUP_COUNT = 3
_configured = False


def configure_logging(level: int = logging.INFO, log_dir: Path | None = None) -> Path:
    """Configure the ``ai_colorist`` logger tree and return the log file path."""
    global _configured
    directory = Path(log_dir) if log_dir is not None else default_log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / LOG_FILE_NAME

    logger = logging.getLogger("ai_colorist")
    logger.setLevel(level)
    logger.propagate = False

    if not logger.handlers:
        formatter = logging.Formatter(_LOG_FORMAT)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        if sys.stderr is not None and not getattr(sys, "frozen", False):
            console = logging.StreamHandler(stream=sys.stderr)
            console.setFormatter(formatter)
            logger.addHandler(console)

    _configured = True
    return log_path


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``ai_colorist`` namespace."""
    if not name.startswith("ai_colorist"):
        name = f"ai_colorist.{name}"
    return logging.getLogger(name)
