"""Logging estructurado (clave=valor) a consola, sin secretos."""

import logging
import sys
from typing import TextIO

_SENSITIVE_MARKERS = ("password", "secret", "token", "apikey", "api_key")


class _RedactFilter(logging.Filter):
    """Red de seguridad: enmascara mensajes que parezcan contener secretos."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        lowered = message.lower()
        if any(marker in lowered for marker in _SENSITIVE_MARKERS):
            record.msg = "[REDACTED: el mensaje contenía datos potencialmente sensibles]"
            record.args = ()
        return True


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    """Logging a consola. `stream=sys.stderr` es obligatorio en servidores MCP por stdio."""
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
