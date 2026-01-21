import logging
import os
from typing import Optional

from rich.logging import RichHandler


def setup_logger(name: str, log_path: str, verbose: bool = False) -> logging.Logger:
    level = logging.DEBUG if verbose else logging.INFO
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.handlers.clear()
    logger.propagate = False

    console_handler = RichHandler(rich_tracebacks=True, show_time=True, show_path=False)
    console_handler.setLevel(level)
    logger.addHandler(console_handler)

    file_handler = _build_file_handler(log_path, level)
    if file_handler:
        logger.addHandler(file_handler)

    return logger


def _build_file_handler(log_path: str, level: int) -> Optional[logging.Handler]:
    try:
        log_dir = os.path.dirname(log_path)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        handler = logging.FileHandler(log_path)
    except (OSError, PermissionError):
        fallback = os.path.abspath("./bootstrapper.log")
        try:
            handler = logging.FileHandler(fallback)
        except (OSError, PermissionError):
            return None
        handler.setLevel(level)
        handler.setFormatter(_file_formatter())
        return handler

    handler.setLevel(level)
    handler.setFormatter(_file_formatter())
    return handler


def _file_formatter() -> logging.Formatter:
    return logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
