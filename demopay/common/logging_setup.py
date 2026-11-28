"""JSON logging with redaction. Services use `logging`, never print."""

from __future__ import annotations

import json
import logging

from demopay.common.redact import redact_text, redact_value


class RedactingJsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        extra = getattr(record, "fields", None)
        if extra:
            payload["fields"] = redact_value(extra)
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload)


def configure_logging(service: str) -> logging.Logger:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingJsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return logging.getLogger(service)
