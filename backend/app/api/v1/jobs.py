import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends

from app.api.deps import DbSession, Limit, Offset
from app.models import JobStatus, JobType
from app.schemas.job import JobCreate, JobRead, JobStatusUpdate
from app.services import job_service
from app.services.job_dispatcher import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", response_model=JobRead, status_code=201)
def create_job(data: JobCreate, db: DbSession):
    return job_service.create_job(db, data)


@router.get("", response_model=list[JobRead])
def list_jobs(
    db: DbSession,
    status: JobStatus | None = None,
    channel_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    job_type: JobType | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return job_service.list_jobs(db, status, channel_id, source_id, job_type, limit, offset)


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: uuid.UUID, db: DbSession):
    return job_service.get_job(db, job_id)


@router.patch("/{job_id}/status", response_model=JobRead)
def update_job_status(job_id: uuid.UUID, data: JobStatusUpdate, db: DbSession):
    return job_service.transition_job(
        db, job_id, data.status, progress=data.progress, error_message=data.error_message
    )


@router.post("/{job_id}/simulate", response_model=JobRead, status_code=202)
def simulate_job(
    job_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: DbSession,
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
):
    return job_service.simulate_job(db, job_id, dispatcher, background_tasks)
