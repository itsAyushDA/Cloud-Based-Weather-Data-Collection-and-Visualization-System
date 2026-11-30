"""Structured JSON logging configuration for CloudWatch Logs and stdout."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any


class JSONFormatter(logging.Formatter):
    """Format log records as single-line JSON objects."""

    EXTRA_FIELDS = (
        "method",
        "path",
        "status",
        "city",
        "duration_ms",
        "remote_addr",
        "error_code",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for field in self.EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload)


def configure_logging(app_logger: logging.Logger, level: str = "INFO") -> None:
    """Attach JSON stdout handler cleanly without duplicating handlers."""
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    app_logger.setLevel(resolved_level)

    for existing in list(app_logger.handlers):
        if getattr(existing, "_is_weather_json_handler", False):
            app_logger.removeHandler(existing)

    handler = logging.StreamHandler()
    handler.setLevel(resolved_level)
    handler.setFormatter(JSONFormatter())
    handler._is_weather_json_handler = True  # type: ignore[attr-defined]
    app_logger.addHandler(handler)
    app_logger.propagate = False
