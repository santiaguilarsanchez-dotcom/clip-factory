import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends

from app.api.deps import DbSession, Limit, Offset
from app.models import SourceStatus, SourceType
from app.schemas.job import JobRead
from app.schemas.source import SourceCreate, SourceRead, SourceUpdate
from app.schemas.transcript import TranscribeRequest
from app.services import source_service, transcribe_job_service
from app.services.job_dispatcher import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/sources", tags=["sources"])


@router.post("", response_model=SourceRead, status_code=201)
def create_source(data: SourceCreate, db: DbSession):
    return source_service.create_source(db, data)


@router.get("", response_model=list[SourceRead])
def list_sources(
    db: DbSession,
    status: SourceStatus | None = None,
    source_type: SourceType | None = None,
    rights_id: uuid.UUID | None = None,
    q: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return source_service.list_sources(db, status, source_type, rights_id, q, limit, offset)


@router.get("/{source_id}", response_model=SourceRead)
def get_source(source_id: uuid.UUID, db: DbSession):
    return source_service.get_source(db, source_id)


@router.patch("/{source_id}", response_model=SourceRead)
def update_source(source_id: uuid.UUID, data: SourceUpdate, db: DbSession):
    return source_service.update_source(db, source_id, data)


@router.post("/{source_id}/transcribe", response_model=JobRead, status_code=202)
def transcribe_source(
    source_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: DbSession,
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    data: TranscribeRequest | None = None,
):
    return transcribe_job_service.request_transcription(
        db, source_id, data or TranscribeRequest(), dispatcher, background_tasks
    )


@router.post("/{source_id}/archive", response_model=SourceRead)
def archive_source(source_id: uuid.UUID, db: DbSession):
    return source_service.archive_source(db, source_id)
