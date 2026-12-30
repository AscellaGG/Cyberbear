import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
MAX_ERROR_LOG_BYTES = 5 * 1024 * 1024
ERROR_LOG_BACKUP_COUNT = 5


def configure_logging():
    error_log_path = Path(
        os.getenv("CYBERBEAR_ERROR_LOG_PATH", PROJECT_DIR / "logs" / "errors.log")
    )
    error_log_path.parent.mkdir(parents=True, exist_ok=True)

    file_handler = RotatingFileHandler(
        error_log_path,
        maxBytes=MAX_ERROR_LOG_BYTES,
        backupCount=ERROR_LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.ERROR)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(), file_handler],
        force=True,
    )
