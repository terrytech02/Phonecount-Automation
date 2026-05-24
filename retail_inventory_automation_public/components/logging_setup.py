from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from components.config import LOG_DIR


def setup_console_logging(force: bool = False) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler()],
        force=force,
    )


def setup_file_logging(force: bool = False) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(
                LOG_DIR / "latest.log",
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            ),
        ],
        force=force,
    )


def ensure_logging_configured() -> None:
    if logging.getLogger().handlers:
        return

    setup_console_logging()
