"""Auditoría en system_logs. Sanea claves sensibles antes de persistir."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import LogLevel, SystemLog

SENSITIVE_MARKERS = ("password", "secret", "token", "key")
REDACTED = "[REDACTED]"


def sanitize_metadata(value: Any) -> Any:
    """Reemplaza el valor de cualquier clave sensible (recursivo en dicts y listas)."""
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            if any(marker in str(key).lower() for marker in SENSITIVE_MARKERS):
                clean[str(key)] = REDACTED
            else:
                clean[str(key)] = sanitize_metadata(item)
        return clean
    if isinstance(value, list | tuple):
        return [sanitize_metadata(item) for item in value]
    return value


def record_log(
    db: Session,
    level: LogLevel | str,
    event: str,
    component: str,
    message: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> SystemLog:
    """Agrega un registro de auditoría a la sesión (flush, sin commit)."""
    log = SystemLog(
        level=LogLevel(level),
        event=event,
        component=component,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata_json=sanitize_metadata(metadata or {}),
    )
    db.add(log)
    db.flush()
    return log
