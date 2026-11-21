import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit, Offset
from app.models import ClipStatus
from app.schemas.clip import ClipCreate, ClipRead, ClipUpdate
from app.services import clip_service

router = APIRouter(prefix="/clips", tags=["clips"])


@router.post("", response_model=ClipRead, status_code=201)
def create_clip(data: ClipCreate, db: DbSession):
    return clip_service.create_clip(db, data)


@router.get("", response_model=list[ClipRead])
def list_clips(
    db: DbSession,
    channel_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    status: ClipStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return clip_service.list_clips(db, channel_id, source_id, status, limit, offset)


@router.get("/{clip_id}", response_model=ClipRead)
def get_clip(clip_id: uuid.UUID, db: DbSession):
    return clip_service.get_clip(db, clip_id)


@router.patch("/{clip_id}", response_model=ClipRead)
def update_clip(clip_id: uuid.UUID, data: ClipUpdate, db: DbSession):
    return clip_service.update_clip(db, clip_id, data)
