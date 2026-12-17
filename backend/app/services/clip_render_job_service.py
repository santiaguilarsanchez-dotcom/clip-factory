"""Clip render request: synchronous validations, rights guard and enqueueing."""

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
        raise ConflictError("The clip is already being rendered")
    if clip.status not in RENDERABLE_STATUSES:
        raise ConflictError(
            f"A clip in status '{clip.status.value}' cannot be rendered again; "
            "move it back to review first"
        )

    # 422: the source must have a real file inside STORAGE_ROOT.
    if not source.file_path:
        raise BusinessValidationError("The source has no file_path: there is no video to render")
    if not storage.resolve_in_storage(source.file_path).is_file():
        raise BusinessValidationError("The source file does not exist on disk")

    # 409: hard rights and platform guard (before creating anything).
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
        "Clip render enqueued",
        "clip",
        clip.id,
        {"job_id": str(job.id), "from_status": previous.value},
    )
    record_log(
        db,
        LogLevel.INFO,
        "job.created",
        COMPONENT,
        "Render job created",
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
