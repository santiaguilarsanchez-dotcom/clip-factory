"""Servicio de fuentes: CRUD, archivado lógico, validación de archivos y auditoría."""

import uuid
from typing import Any, Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import LogLevel, Rights, Source, SourceStatus, SourceType
from app.schemas.source import SourceCreate, SourceUpdate
from app.services import storage
from app.services.audit import record_log
from app.services.common import apply_update, utcnow
from app.services.errors import ConflictError, NotFoundError
from app.services.rights_service import is_rights_valid

COMPONENT = "source_service"


class _SourceLike(Protocol):
    status: Any
    rights: Any


def source_authorization(source: _SourceLike) -> tuple[bool, str]:
    """Estado efectivo de autorización de una fuente (estado propio + permiso)."""
    if source.status == SourceStatus.BLOCKED:
        return False, "La fuente está bloqueada"
    if source.status == SourceStatus.ARCHIVED:
        return False, "La fuente está archivada"
    return is_rights_valid(source.rights)


def get_source(db: Session, source_id: uuid.UUID) -> Source:
    source = db.get(Source, source_id, options=[selectinload(Source.rights)])
    if source is None:
        raise NotFoundError("Fuente no encontrada")
    return source


def list_sources(
    db: Session,
    status: SourceStatus | None = None,
    source_type: SourceType | None = None,
    rights_id: uuid.UUID | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Source]:
    stmt = select(Source).options(selectinload(Source.rights)).order_by(Source.created_at.desc())
    if status is not None:
        stmt = stmt.where(Source.status == status)
    if source_type is not None:
        stmt = stmt.where(Source.source_type == source_type)
    if rights_id is not None:
        stmt = stmt.where(Source.rights_id == rights_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Source.name.ilike(like), Source.creator_name.ilike(like)))
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def _require_rights(db: Session, rights_id: uuid.UUID | None) -> None:
    if rights_id is not None and db.get(Rights, rights_id) is None:
        raise NotFoundError("Rights no encontrado")


def _file_fields(db: Session, file_path: str | None, exclude_id: uuid.UUID | None) -> dict:
    """Valida la ruta y calcula hash/tamaño si el archivo existe (sin copiarlo)."""
    if not file_path:
        return {"file_path": None, "sha256_checksum": None, "file_size_bytes": None}
    resolved = storage.resolve_in_storage(file_path)
    values: dict[str, Any] = {
        "file_path": storage.to_relative(resolved),
        "sha256_checksum": None,
        "file_size_bytes": None,
    }
    info = storage.file_info(resolved)
    if info is not None:
        sha, size = info
        stmt = select(Source.id).where(
            Source.sha256_checksum == sha, Source.status != SourceStatus.ARCHIVED
        )
        if exclude_id is not None:
            stmt = stmt.where(Source.id != exclude_id)
        duplicate = db.scalar(stmt)
        if duplicate is not None:
            raise ConflictError(f"Archivo duplicado: ya registrado en la fuente {duplicate}")
        values["sha256_checksum"] = sha
        values["file_size_bytes"] = size
    return values


def create_source(db: Session, data: SourceCreate) -> Source:
    _require_rights(db, data.rights_id)
    values = data.model_dump()
    values.update(_file_fields(db, data.file_path, None))
    source = Source(**values)
    db.add(source)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "source.created",
        COMPONENT,
        "Fuente creada",
        "source",
        source.id,
        {"source_type": source.source_type.value, "has_checksum": bool(source.sha256_checksum)},
    )
    db.commit()
    return get_source(db, source.id)


def update_source(db: Session, source_id: uuid.UUID, data: SourceUpdate) -> Source:
    source = get_source(db, source_id)
    changes = data.model_dump(exclude_unset=True)
    if "rights_id" in changes:
        _require_rights(db, changes["rights_id"])
    if "file_path" in changes:
        changes.update(_file_fields(db, changes["file_path"], source.id))
    changed = apply_update(
        source,
        changes,
        nullable={
            "file_path",
            "allowed_url",
            "description",
            "rights_id",
            "sha256_checksum",
            "file_size_bytes",
        },
    )
    if "status" in changed:
        source.archived_at = utcnow() if source.status == SourceStatus.ARCHIVED else None
    record_log(
        db,
        LogLevel.INFO,
        "source.updated",
        COMPONENT,
        "Fuente actualizada",
        "source",
        source.id,
        {"changed_fields": changed},
    )
    db.commit()
    db.expire(source)
    return get_source(db, source.id)


def archive_source(db: Session, source_id: uuid.UUID) -> Source:
    source = get_source(db, source_id)
    if source.status == SourceStatus.ARCHIVED:
        raise ConflictError("La fuente ya está archivada")
    source.status = SourceStatus.ARCHIVED
    source.archived_at = utcnow()
    record_log(
        db, LogLevel.INFO, "source.archived", COMPONENT, "Fuente archivada", "source", source.id
    )
    db.commit()
    return get_source(db, source.id)
