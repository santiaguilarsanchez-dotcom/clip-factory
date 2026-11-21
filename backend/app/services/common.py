"""Utilidades compartidas por los servicios."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any


def utcnow() -> datetime:
    return datetime.now(UTC)


def apply_update(obj: Any, changes: dict[str, Any], nullable: Iterable[str]) -> list[str]:
    """Aplica cambios parciales; ignora None en campos no anulables. Devuelve campos cambiados."""
    allowed_null = set(nullable)
    changed: list[str] = []
    for field, value in changes.items():
        if value is None and field not in allowed_null:
            continue
        if getattr(obj, field) != value:
            setattr(obj, field, value)
            changed.append(field)
    return changed


def as_uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
