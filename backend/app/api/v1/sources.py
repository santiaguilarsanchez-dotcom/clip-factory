import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit, Offset
from app.models import SourceStatus, SourceType
from app.schemas.source import SourceCreate, SourceRead, SourceUpdate
from app.services import source_service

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


@router.post("/{source_id}/archive", response_model=SourceRead)
def archive_source(source_id: uuid.UUID, db: DbSession):
    return source_service.archive_source(db, source_id)
