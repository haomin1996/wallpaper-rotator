import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import state_dir


LOG_FILE = state_dir() / "app.log"


def setup_logging() -> None:
    state_dir().mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=3)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers = [handler]
