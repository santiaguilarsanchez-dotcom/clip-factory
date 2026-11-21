import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import FileResponse

from app.api.deps import DbSession, Limit, Offset
from app.models import ClipStatus
from app.schemas.clip import ClipCreate, ClipRead, ClipUpdate
from app.schemas.job import JobRead
from app.services import clip_render_job_service, clip_service
from app.services.job_dispatcher import JobDispatcher, get_job_dispatcher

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


@router.post("/{clip_id}/render", response_model=JobRead, status_code=202)
def render_clip(
    clip_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: DbSession,
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
):
    return clip_render_job_service.request_render(db, clip_id, dispatcher, background_tasks)


@router.get("/{clip_id}/media", response_class=FileResponse)
def clip_media(clip_id: uuid.UUID, db: DbSession):
    path = clip_service.resolve_clip_media(db, clip_id)
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{clip_id}.mp4",
        content_disposition_type="inline",
    )
