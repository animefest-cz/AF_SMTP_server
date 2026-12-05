from __future__ import annotations

import json
import logging
import os
import sys
import warnings
from contextvars import ContextVar
from datetime import UTC, datetime

from .exceptions import MailConfigurationError

# Identifies the message being processed; copied into worker threads, so every
# log line produced while handling one message carries the same reference.
message_ref: ContextVar[str] = ContextVar("message_ref", default="-")

TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s [%(message_ref)s]: %(message)s"


class _MessageRefFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.message_ref = message_ref.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line, including ``mail_*`` fields passed via ``extra``."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message_ref": getattr(record, "message_ref", "-"),
            "message": record.getMessage(),
        }
        entry.update({key: value for key, value in vars(record).items() if key.startswith("mail_")})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging() -> None:
    """Configure logging from ``LOG_LEVEL`` (default INFO) and ``LOG_FORMAT`` (text or json)."""
    level_name = os.getenv("LOG_LEVEL", "").strip().upper() or "INFO"
    log_format = os.getenv("LOG_FORMAT", "").strip().lower() or "text"

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(_MessageRefFilter())
    handler.setFormatter(JsonFormatter() if log_format == "json" else logging.Formatter(TEXT_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [handler]

    if level_name not in logging.getLevelNamesMapping() or log_format not in {"text", "json"}:
        root.setLevel(logging.INFO)
        raise MailConfigurationError(
            "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL and LOG_FORMAT must be text or json"
        )
    root.setLevel(level_name)
    if root.level > logging.DEBUG:
        # aiosmtpd repeats per-command notices and an AUTH-without-TLS warning on every connection.
        logging.getLogger("mail.log").setLevel(logging.ERROR)
        warnings.filterwarnings("ignore", message="Requiring AUTH while not requiring TLS")
