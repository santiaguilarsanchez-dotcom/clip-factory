"""Job service: CRUD, state machine, rights control and the publishing block."""

import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Channel,
    Clip,
    ClipStatus,
    JobStatus,
    JobType,
    LogLevel,
    ProcessingJob,
    Source,
)
from app.schemas.job import JobCreate
from app.services.audit import record_log
from app.services.common import utcnow
from app.services.errors import (
    BusinessValidationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.services.rights_service import check_platform_allowed
from app.services.source_service import source_authorization

if TYPE_CHECKING:
    from app.services.job_dispatcher import JobDispatcher

COMPONENT = "job_service"

PUBLISH_DISABLED_MESSAGE = (
    "Real publishing is disabled in this version: "
    "a job cannot move to the 'published' state"
)

ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.RECEIVED: frozenset({JobStatus.ANALYZING, JobStatus.REJECTED, JobStatus.ERROR}),
    JobStatus.ANALYZING: frozenset({JobStatus.CANDIDATE, JobStatus.REJECTED, JobStatus.ERROR}),
    JobStatus.CANDIDATE: frozenset({JobStatus.EDITING, JobStatus.REJECTED, JobStatus.ERROR}),
    JobStatus.EDITING: frozenset({JobStatus.REVIEW, JobStatus.REJECTED, JobStatus.ERROR}),
    JobStatus.REVIEW: frozenset(
        {JobStatus.APPROVED, JobStatus.EDITING, JobStatus.REJECTED, JobStatus.ERROR}
    ),
    JobStatus.APPROVED: frozenset({JobStatus.SCHEDULED, JobStatus.REJECTED, JobStatus.ERROR}),
    JobStatus.SCHEDULED: frozenset(
        {JobStatus.PUBLISHED, JobStatus.APPROVED, JobStatus.REJECTED, JobStatus.ERROR}
    ),
    JobStatus.PUBLISHED: frozenset(),
    JobStatus.REJECTED: frozenset(),
    JobStatus.ERROR: frozenset({JobStatus.RECEIVED, JobStatus.REJECTED}),
}

# Transitions that require a source with verified, current Rights.
RIGHTS_GUARDED_STATUSES = frozenset(
    {JobStatus.ANALYZING, JobStatus.EDITING, JobStatus.APPROVED, JobStatus.SCHEDULED}
)
TERMINAL_STATUSES = frozenset({JobStatus.PUBLISHED, JobStatus.REJECTED, JobStatus.ERROR})

# Statuses that mean "a worker is on it".
ACTIVE_STATUSES = (JobStatus.ANALYZING, JobStatus.EDITING)
STALE_JOB_MESSAGE = (
    "The job was left orphaned: it stopped making progress, most likely because the worker "
    "stopped. It can be retried."
)


def get_job(db: Session, job_id: uuid.UUID) -> ProcessingJob:
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    return job


def list_jobs(
    db: Session,
    status: JobStatus | None = None,
    channel_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    job_type: JobType | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[ProcessingJob]:
    stmt = select(ProcessingJob).order_by(ProcessingJob.created_at.desc())
    if status is not None:
        stmt = stmt.where(ProcessingJob.status == status)
    if channel_id is not None:
        stmt = stmt.where(ProcessingJob.channel_id == channel_id)
    if source_id is not None:
        stmt = stmt.where(ProcessingJob.source_id == source_id)
    if job_type is not None:
        stmt = stmt.where(ProcessingJob.job_type == job_type)
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def create_job(db: Session, data: JobCreate) -> ProcessingJob:
    if data.channel_id is not None and db.get(Channel, data.channel_id) is None:
        raise NotFoundError("Channel not found")
    if data.source_id is not None and db.get(Source, data.source_id) is None:
        raise NotFoundError("Source not found")
    job = ProcessingJob(**data.model_dump())
    db.add(job)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "job.created",
        COMPONENT,
        "Job created",
        "processing_job",
        job.id,
        {"job_type": job.job_type.value},
    )
    db.commit()
    db.refresh(job)
    return job


def _block(
    db: Session,
    job: ProcessingJob,
    event: str,
    message: str,
    target: JobStatus,
) -> None:
    """Record a warning (persisted) and raise 409."""
    record_log(
        db,
        LogLevel.WARNING,
        event,
        COMPONENT,
        message,
        "processing_job",
        job.id,
        {"from_status": job.status.value, "to_status": target.value},
    )
    db.commit()
    raise ConflictError(message)


def assert_job_rights(db: Session, job: ProcessingJob, target: JobStatus) -> None:
    """Rights and platform guard for a job with a source; 409 + warning on failure."""
    if job.source_id is None:
        return
    source = db.get(Source, job.source_id, options=[selectinload(Source.rights)])
    authorized, reason = (
        source_authorization(source) if source else (False, "The source does not exist")
    )
    if not authorized:
        _block(
            db,
            job,
            "job.rights_blocked",
            f"Transition to '{target.value}' blocked by rights control: {reason}",
            target,
        )
    if job.channel_id is not None and source is not None:
        channel = db.get(Channel, job.channel_id)
        if channel is not None:
            allowed, reason = check_platform_allowed(source.rights, channel.platform)
            if not allowed:
                _block(
                    db,
                    job,
                    "job.platform_blocked",
                    f"Transition to '{target.value}' blocked by rights control: {reason}",
                    target,
                )


def transition_job(
    db: Session,
    job_id: uuid.UUID,
    target: JobStatus,
    *,
    progress: int | None = None,
    error_message: str | None = None,
    mark_completed: bool = False,
    output_payload: dict[str, Any] | None = None,
) -> ProcessingJob:
    """`mark_completed` sets `completed_at` when closing a run (non-terminal state)."""
    job = get_job(db, job_id)
    current = job.status

    if target == JobStatus.PUBLISHED:
        _block(db, job, "job.publish_blocked", PUBLISH_DISABLED_MESSAGE, target)
    if target == current:
        raise ConflictError(f"The job is already in status '{current.value}'")
    if target not in ALLOWED_TRANSITIONS[current]:
        _block(
            db,
            job,
            "job.transition_invalid",
            f"Transition not allowed: '{current.value}' -> '{target.value}'",
            target,
        )
    if progress is not None and not 0 <= progress <= 100:
        raise BusinessValidationError("progress must be between 0 and 100")

    if target in RIGHTS_GUARDED_STATUSES:
        assert_job_rights(db, job, target)

    now = utcnow()
    job.status = target
    if progress is not None:
        job.progress = progress
    if output_payload is not None:
        job.output_payload = output_payload
    if target == JobStatus.ANALYZING and job.started_at is None:
        job.started_at = now
    job.completed_at = now if (target in TERMINAL_STATUSES or mark_completed) else None
    if target == JobStatus.ERROR:
        job.error_message = (error_message or "Unspecified error")[:2000]
    elif current == JobStatus.ERROR:
        job.error_message = None
        if target == JobStatus.RECEIVED:
            job.progress = 0
            job.started_at = None

    record_log(
        db,
        LogLevel.ERROR if target == JobStatus.ERROR else LogLevel.INFO,
        "job.status_changed",
        COMPONENT,
        f"Job: '{current.value}' -> '{target.value}'",
        "processing_job",
        job.id,
        {"from_status": current.value, "to_status": target.value, "progress": job.progress},
    )
    db.commit()
    db.refresh(job)
    return job


def recover_stale_jobs(
    db: Session, timeout_seconds: int, skip_ids: set[uuid.UUID] | None = None
) -> list[uuid.UUID]:
    """Move orphaned analyzing/editing jobs to `error`; return their ids.

    `skip_ids` are jobs the queue still holds: they are waiting or will be retried.
    """
    stale = (
        ProcessingJob.status.in_(ACTIVE_STATUSES),
        ProcessingJob.updated_at < utcnow() - timedelta(seconds=timeout_seconds),
    )
    candidates = db.scalars(select(ProcessingJob.id).where(*stale)).all()
    recovered = []
    for job_id in set(candidates) - (skip_ids or set()):
        # Re-check under a row lock: another sweep or a late worker may have touched it.
        job = db.scalars(
            select(ProcessingJob)
            .where(ProcessingJob.id == job_id, *stale)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).first()
        if job is None:
            continue
        # A clip left in `rendering` cannot be rendered again, so release it too.
        for clip in db.scalars(
            select(Clip).where(Clip.job_id == job_id, Clip.status == ClipStatus.RENDERING)
        ):
            clip.status = ClipStatus.ERROR
        record_log(
            db,
            LogLevel.WARNING,
            "job.stale_recovered",
            "worker",
            STALE_JOB_MESSAGE,
            "processing_job",
            job_id,
            {"from_status": job.status.value, "timeout_seconds": timeout_seconds},
        )
        # Commits the clip, the log and the job together.
        transition_job(db, job_id, JobStatus.ERROR, error_message=STALE_JOB_MESSAGE)
        recovered.append(job_id)
    return recovered


def set_progress(db: Session, job_id: uuid.UUID, progress: int) -> ProcessingJob:
    if not 0 <= progress <= 100:
        raise BusinessValidationError("progress must be between 0 and 100")
    job = get_job(db, job_id)
    job.progress = progress
    db.commit()
    db.refresh(job)
    return job


def simulate_job(
    db: Session,
    job_id: uuid.UUID,
    dispatcher: "JobDispatcher",
    background_tasks: BackgroundTasks,
) -> ProcessingJob:
    """Start the safe simulation: synchronous first step (with rights control)."""
    job = get_job(db, job_id)
    if job.status != JobStatus.RECEIVED:
        raise ConflictError("Only jobs in 'received' status can be simulated")
    job = transition_job(db, job_id, JobStatus.ANALYZING, progress=10)
    record_log(
        db,
        LogLevel.INFO,
        "job.simulation_queued",
        COMPONENT,
        "Safe simulation enqueued (no FFmpeg, Whisper or external services)",
        "processing_job",
        job.id,
    )
    db.commit()
    try:
        dispatcher.dispatch(job.id, background_tasks)
    except ServiceUnavailableError as exc:
        # The job was not enqueued: do not leave it stuck in 'analyzing'.
        transition_job(db, job_id, JobStatus.ERROR, error_message=exc.message)
        raise
    return job
