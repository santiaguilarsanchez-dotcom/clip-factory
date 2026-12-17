"""Structured logging (key=value) to console, without secrets."""

import logging
import sys
from typing import TextIO

_SENSITIVE_MARKERS = ("password", "secret", "token", "apikey", "api_key")


class _RedactFilter(logging.Filter):
    """Safety net: mask messages that look like they contain secrets."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        lowered = message.lower()
        if any(marker in lowered for marker in _SENSITIVE_MARKERS):
            record.msg = "[REDACTED: the message contained potentially sensitive data]"
            record.args = ()
        return True


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    """Console logging. `stream=sys.stderr` is mandatory in stdio MCP servers."""
    handler = logging.StreamHandler(stream or sys.stderr)  # stdout belongs to MCP stdio
    handler.setFormatter(
        logging.Formatter(
            "ts=%(asctime)s level=%(levelname)s logger=%(name)s msg=%(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    handler.addFilter(_RedactFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
