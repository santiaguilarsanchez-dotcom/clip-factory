"""Solicitud de transcripción de una fuente: validaciones síncronas y encolado."""

import uuid
from typing import TYPE_CHECKING

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.models import Channel, JobStatus, JobType, LogLevel, ProcessingJob
from app.schemas.transcript import TranscribeRequest
from app.services import job_service, source_service, storage
from app.services.audit import record_log
from app.services.common import utcnow
from app.services.errors import (
    BusinessValidationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.services.job_dispatcher import TRANSCRIBE_TASK
from app.services.rights_service import check_platform_allowed

if TYPE_CHECKING:
    from app.services.job_dispatcher import JobDispatcher

COMPONENT = "transcribe_job_service"


def _blocked(db: Session, source_id: uuid.UUID, event: str, message: str) -> None:
    record_log(
        db,
        LogLevel.WARNING,
        event,
        COMPONENT,
        message,
        "source",
        source_id,
        {"requested_action": "transcribe"},
    )
    db.commit()
    raise ConflictError(message)


def request_transcription(
    db: Session,
    source_id: uuid.UUID,
    request: TranscribeRequest,
    dispatcher: "JobDispatcher",
    background_tasks: BackgroundTasks,
) -> ProcessingJob:
    source = source_service.get_source(db, source_id)

    # 1) El archivo debe existir físicamente dentro de STORAGE_ROOT.
    if not source.file_path:
        raise BusinessValidationError(
            "La fuente no tiene file_path: no hay archivo que transcribir"
        )
    resolved = storage.resolve_in_storage(source.file_path)
    if not resolved.is_file():
        raise BusinessValidationError("El archivo de la fuente no existe en disco")

    channel = None
    if request.channel_id is not None:
        channel = db.get(Channel, request.channel_id)
        if channel is None:
            raise NotFoundError("Canal no encontrado")

    # 2) Guardián duro de derechos (y de plataforma si hay canal): 409 inmediato.
    authorized, reason = source_service.source_authorization(source)
    if not authorized:
        _blocked(
            db,
            source.id,
            "transcribe.rights_blocked",
            f"Transcripción bloqueada por control de derechos: {reason}",
        )
    if channel is not None:
        allowed, reason = check_platform_allowed(source.rights, channel.platform)
        if not allowed:
            _blocked(
                db,
                source.id,
                "transcribe.platform_blocked",
                f"Transcripción bloqueada por control de derechos: {reason}",
            )

    # 3) Trabajo ya en `analyzing` (el guardián acaba de aprobarse) y encolado.
    job = ProcessingJob(
        job_type=JobType.TRANSCRIBE,
        status=JobStatus.ANALYZING,
        priority=request.priority,
        channel_id=request.channel_id,
        source_id=source.id,
        input_payload={"language": request.language} if request.language else {},
        progress=10,
        started_at=utcnow(),
        is_demo=source.is_demo,
    )
    db.add(job)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "job.created",
        COMPONENT,
        "Trabajo de transcripción creado",
        "processing_job",
        job.id,
        {"job_type": "transcribe", "source_id": str(source.id)},
    )
    record_log(
        db,
        LogLevel.INFO,
        "job.transcribe_queued",
        COMPONENT,
        "Transcripción encolada",
        "processing_job",
        job.id,
    )
    db.commit()
    db.refresh(job)

    try:
        dispatcher.dispatch(job.id, background_tasks, TRANSCRIBE_TASK)
    except ServiceUnavailableError as exc:
        job_service.transition_job(db, job.id, JobStatus.ERROR, error_message=exc.message)
        raise
    return job
