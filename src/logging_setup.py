"""Structured JSON-lines logging to logs/app.log (and stdout when EQUITY_LOG_STDOUT=1, for containers)."""
import json
import logging
import os
import sys

from .config import LOG_PATH

_DONE = False


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                   "logger": record.name, "msg": record.getMessage()}
        extra = getattr(record, "record", None)
        if isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, default=str)


def setup_logging() -> None:
    global _DONE
    if _DONE:
        return
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("equity")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if os.environ.get("EQUITY_LOG_STDOUT") == "1":
        stream = logging.StreamHandler(sys.stdout)
        stream.setFormatter(JsonFormatter())
        root.addHandler(stream)
    _DONE = True
