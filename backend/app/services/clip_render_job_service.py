"""Solicitud de render de un clip: validaciones síncronas, guardián de derechos y encolado."""

import uuid
from typing import TYPE_CHECKING

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.models import Clip, ClipStatus, JobStatus, JobType, LogLevel, ProcessingJob
from app.services import clip_service, job_service, source_service, storage
from app.services.audit import record_log
from app.services.common import utcnow
from app.services.errors import BusinessValidationError, ConflictError, ServiceUnavailableError
from app.services.job_dispatcher import CLIP_RENDER_TASK

if TYPE_CHECKING:
    from app.services.job_dispatcher import JobDispatcher

COMPONENT = "clip_render_job_service"
RENDERABLE_STATUSES = {
    ClipStatus.CANDIDATE,
    ClipStatus.REVIEW,
    ClipStatus.REJECTED,
    ClipStatus.ERROR,
}


def request_render(
    db: Session,
    clip_id: uuid.UUID,
    dispatcher: "JobDispatcher",
    background_tasks: BackgroundTasks,
) -> ProcessingJob:
    clip: Clip = clip_service.get_clip(db, clip_id)
    source = source_service.get_source(db, clip.source_id)

    if clip.status == ClipStatus.RENDERING:
        raise ConflictError("El clip ya se está renderizando")
    if clip.status not in RENDERABLE_STATUSES:
        raise ConflictError(
            f"Un clip en estado '{clip.status.value}' no se puede renderizar de nuevo; "
            "devuélvelo antes a revisión"
        )

    # 422: la fuente debe tener un archivo real dentro de STORAGE_ROOT.
    if not source.file_path:
        raise BusinessValidationError("La fuente no tiene file_path: no hay video que renderizar")
    if not storage.resolve_in_storage(source.file_path).is_file():
        raise BusinessValidationError("El archivo de la fuente no existe en disco")

    # 409: guardián duro de derechos y plataforma (antes de crear nada).
    clip_service.assert_clip_rights(db, clip, clip.channel_id, "Render", ClipStatus.RENDERING)

    job = ProcessingJob(
        job_type=JobType.CLIP_RENDER,
        status=JobStatus.EDITING,
        priority=5,
        channel_id=clip.channel_id,
        source_id=clip.source_id,
        input_payload={"clip_id": str(clip.id)},
        progress=10,
        started_at=utcnow(),
        is_demo=clip.is_demo,
    )
    db.add(job)
    db.flush()
    previous = clip.status
    clip.status = ClipStatus.RENDERING
    clip.job_id = job.id
    record_log(
        db,
        LogLevel.INFO,
        "clip.render_queued",
        COMPONENT,
        "Render de clip encolado",
        "clip",
        clip.id,
        {"job_id": str(job.id), "from_status": previous.value},
    )
    record_log(
        db,
        LogLevel.INFO,
        "job.created",
        COMPONENT,
        "Trabajo de render creado",
        "processing_job",
        job.id,
        {"job_type": "clip_render", "clip_id": str(clip.id)},
    )
    db.commit()
    db.refresh(job)

    try:
        dispatcher.dispatch(job.id, background_tasks, CLIP_RENDER_TASK)
    except ServiceUnavailableError as exc:
        job_service.transition_job(db, job.id, JobStatus.ERROR, error_message=exc.message)
        clip.status = ClipStatus.ERROR
        db.commit()
        raise
    return job
