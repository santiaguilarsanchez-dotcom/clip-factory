"""Servicio de clips: CRUD, rutas seguras y guardián de derechos para la aprobación."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Channel,
    Clip,
    ClipStatus,
    LogLevel,
    ProcessingJob,
    Source,
    Transcript,
)
from app.schemas.clip import ClipCreate, ClipUpdate
from app.services import storage
from app.services.audit import record_log
from app.services.common import apply_update
from app.services.errors import BusinessValidationError, ConflictError, NotFoundError
from app.services.rights_service import check_platform_allowed
from app.services.source_service import get_source, source_authorization

COMPONENT = "clip_service"
NULLABLE_FIELDS = {
    "channel_id",
    "transcript_id",
    "editorial_score",
    "editorial_reason",
    "output_path",
    "subtitle_path",
    "notes",
}


def get_clip(db: Session, clip_id: uuid.UUID) -> Clip:
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise NotFoundError("Clip no encontrado")
    return clip


def count_clips_by_status(db: Session) -> dict[str, int]:
    """Número de clips por estado (todos los estados presentes, aunque sea con 0)."""
    rows = db.execute(select(Clip.status, func.count()).group_by(Clip.status)).all()
    counts = {status.value: total for status, total in rows}
    return {status.value: counts.get(status.value, 0) for status in ClipStatus}


def list_clips(
    db: Session,
    channel_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    status: ClipStatus | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Clip]:
    stmt = select(Clip).order_by(Clip.created_at.desc())
    if channel_id is not None:
        stmt = stmt.where(Clip.channel_id == channel_id)
    if source_id is not None:
        stmt = stmt.where(Clip.source_id == source_id)
    if status is not None:
        stmt = stmt.where(Clip.status == status)
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def _safe_relative(path: str | None) -> str | None:
    """Valida contra STORAGE_ROOT (anti path traversal) y devuelve la ruta relativa posix."""
    if path is None or not path.strip():
        return None
    return storage.to_relative(storage.resolve_in_storage(path))


def _check_references(db: Session, values: dict[str, Any]) -> None:
    source_id = values.get("source_id")
    if source_id is not None and db.get(Source, source_id) is None:
        raise NotFoundError("Fuente no encontrada")
    if values.get("channel_id") is not None and db.get(Channel, values["channel_id"]) is None:
        raise NotFoundError("Canal no encontrado")
    if values.get("job_id") is not None and db.get(ProcessingJob, values["job_id"]) is None:
        raise NotFoundError("Trabajo no encontrado")
    transcript_id = values.get("transcript_id")
    if transcript_id is not None:
        transcript = db.get(Transcript, transcript_id)
        if transcript is None:
            raise NotFoundError("Transcripción no encontrada")
        if source_id is not None and transcript.source_id != source_id:
            raise BusinessValidationError("La transcripción pertenece a otra fuente")


def create_clip(db: Session, data: ClipCreate) -> Clip:
    values = data.model_dump()
    _check_references(db, values)
    values["output_path"] = _safe_relative(values["output_path"])
    values["subtitle_path"] = _safe_relative(values["subtitle_path"])
    clip = Clip(**values)
    db.add(clip)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "clip.created",
        COMPONENT,
        "Clip creado",
        "clip",
        clip.id,
        {"source_id": str(clip.source_id), "start_sec": clip.start_sec, "end_sec": clip.end_sec},
    )
    db.commit()
    db.refresh(clip)
    return clip


def _block(db: Session, clip: Clip, event: str, message: str, target: ClipStatus) -> None:
    """Registra un warning (persistido) y lanza 409."""
    record_log(
        db,
        LogLevel.WARNING,
        event,
        COMPONENT,
        message,
        "clip",
        clip.id,
        {"from_status": clip.status.value, "to_status": target.value},
    )
    db.commit()
    raise ConflictError(message)


def assert_clip_rights(
    db: Session,
    clip: Clip,
    channel_id: uuid.UUID | None,
    action: str,
    target: ClipStatus,
) -> None:
    """Guardián duro: Rights verificado y vigente y, con canal, plataforma permitida (409)."""
    source = get_source(db, clip.source_id)
    authorized, reason = source_authorization(source)
    if not authorized:
        _block(
            db,
            clip,
            "clip.rights_blocked",
            f"{action} bloqueada por control de derechos: {reason}",
            target,
        )
    if channel_id is not None:
        channel = db.get(Channel, channel_id)
        if channel is not None:
            allowed, reason = check_platform_allowed(source.rights, channel.platform)
            if not allowed:
                _block(
                    db,
                    clip,
                    "clip.platform_blocked",
                    f"{action} bloqueada por control de derechos: {reason}",
                    target,
                )


def _ensure_can_approve(db: Session, clip: Clip, channel_id: uuid.UUID | None) -> None:
    assert_clip_rights(db, clip, channel_id, "Aprobación", ClipStatus.APPROVED)


def resolve_clip_media(db: Session, clip_id: uuid.UUID):
    """Ruta validada del MP4 renderizado; 404 si el clip aún no tiene video."""
    clip = get_clip(db, clip_id)
    if not clip.output_path:
        raise NotFoundError("El clip aún no tiene un video renderizado")
    path = storage.resolve_in_storage(clip.output_path)  # 422 si intenta salir de STORAGE_ROOT
    if not path.is_file():
        raise NotFoundError("El archivo de video del clip no existe en el almacenamiento")
    return path


def update_clip(db: Session, clip_id: uuid.UUID, data: ClipUpdate) -> Clip:
    clip = get_clip(db, clip_id)
    changes = data.model_dump(exclude_unset=True)
    new_status = changes.get("status")
    previous_status = clip.status

    _check_references(
        db,
        {
            "channel_id": changes.get("channel_id"),
            "transcript_id": changes.get("transcript_id"),
            "source_id": clip.source_id if "transcript_id" in changes else None,
        },
    )
    for field in ("output_path", "subtitle_path"):
        if field in changes:
            changes[field] = _safe_relative(changes[field])

    start = changes.get("start_sec", clip.start_sec)
    end = changes.get("end_sec", clip.end_sec)
    if end is None or start is None or end <= start:
        raise BusinessValidationError("end_sec debe ser mayor que start_sec")

    if new_status == ClipStatus.APPROVED and previous_status != ClipStatus.APPROVED:
        # Se evalúa con el canal resultante, sin mutar el clip antes de decidir.
        _ensure_can_approve(db, clip, changes.get("channel_id", clip.channel_id))

    changed = apply_update(clip, changes, nullable=NULLABLE_FIELDS)
    record_log(
        db,
        LogLevel.INFO,
        "clip.status_changed" if "status" in changed else "clip.updated",
        COMPONENT,
        "Clip actualizado",
        "clip",
        clip.id,
        {
            "changed_fields": changed,
            "from_status": previous_status.value,
            "to_status": clip.status.value,
        },
    )
    db.commit()
    db.refresh(clip)
    return clip
