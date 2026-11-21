"""Servicio de derechos (Rights) y validación de vigencia."""

import uuid
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LogLevel, Rights, VerificationStatus
from app.schemas.rights import RightsCreate, RightsUpdate
from app.services.audit import record_log
from app.services.common import apply_update, utcnow
from app.services.errors import BusinessValidationError, NotFoundError

COMPONENT = "rights_service"


class _RightsLike(Protocol):
    verification_status: Any
    valid_from: datetime | None
    valid_until: datetime | None


def is_rights_valid(rights: _RightsLike | None, now: datetime | None = None) -> tuple[bool, str]:
    """Indica si un permiso está vigente y verificado, con el motivo en español."""
    if rights is None:
        return False, "Sin permiso (Rights) asignado"
    now = now or utcnow()
    status = rights.verification_status
    if status == VerificationStatus.PENDING:
        return False, "El permiso está pendiente de verificación"
    if status == VerificationStatus.EXPIRED:
        return False, "El permiso está vencido"
    if status == VerificationStatus.REVOKED:
        return False, "El permiso fue revocado"
    if status == VerificationStatus.AMBIGUOUS:
        return False, "El permiso es ambiguo y requiere revisión"
    if rights.valid_from is not None and rights.valid_from > now:
        return False, "El permiso aún no está vigente"
    if rights.valid_until is not None and rights.valid_until < now:
        return False, "El permiso está vencido (valid_until ya pasó)"
    return True, "Permiso verificado y vigente"


def check_platform_allowed(rights: Any, platform: Any) -> tuple[bool, str]:
    """Comprueba que la plataforma esté en `allowed_platforms` (lista vacía = sin restricción)."""
    allowed = list(getattr(rights, "allowed_platforms", None) or [])
    if not allowed:
        return True, "El permiso no restringe plataformas"
    name = getattr(platform, "value", platform)
    if name in allowed:
        return True, "Plataforma permitida por el permiso"
    return False, (
        f"La plataforma '{name}' no está permitida por el acuerdo de derechos "
        f"(permitidas: {', '.join(sorted(map(str, allowed)))})"
    )


def validate_rights_for_channel(
    rights: _RightsLike | None, platform: Any, now: datetime | None = None
) -> tuple[bool, str]:
    """Estado verificado + vigencia (`is_rights_valid`) y plataforma del canal permitida."""
    valid, reason = is_rights_valid(rights, now)
    if not valid:
        return False, reason
    return check_platform_allowed(rights, platform)


def get_rights(db: Session, rights_id: uuid.UUID) -> Rights:
    rights = db.get(Rights, rights_id)
    if rights is None:
        raise NotFoundError("Rights no encontrado")
    return rights


def list_rights(
    db: Session,
    verification_status: VerificationStatus | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Rights]:
    stmt = select(Rights).order_by(Rights.created_at.desc())
    if verification_status is not None:
        stmt = stmt.where(Rights.verification_status == verification_status)
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def create_rights(db: Session, data: RightsCreate) -> Rights:
    rights = Rights(**data.model_dump())
    db.add(rights)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "rights.created",
        COMPONENT,
        "Rights creado",
        "rights",
        rights.id,
        {"verification_status": rights.verification_status.value},
    )
    db.commit()
    db.refresh(rights)
    return rights


def update_rights(db: Session, rights_id: uuid.UUID, data: RightsUpdate) -> Rights:
    rights = get_rights(db, rights_id)
    changed = apply_update(
        rights,
        data.model_dump(exclude_unset=True),
        nullable={"commercial_use_allowed", "restrictions", "valid_from", "valid_until"},
    )
    if (
        rights.valid_from is not None
        and rights.valid_until is not None
        and rights.valid_until < rights.valid_from
    ):
        db.rollback()
        raise BusinessValidationError("valid_until no puede ser anterior a valid_from")
    record_log(
        db,
        LogLevel.INFO,
        "rights.updated",
        COMPONENT,
        "Rights actualizado",
        "rights",
        rights.id,
        {"changed_fields": changed},
    )
    db.commit()
    db.refresh(rights)
    return rights
