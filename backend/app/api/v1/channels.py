import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit, Offset
from app.models import ChannelPlatform, ChannelStatus
from app.schemas.channel import ChannelCreate, ChannelRead, ChannelUpdate
from app.services import channel_service

router = APIRouter(prefix="/channels", tags=["channels"])


@router.post("", response_model=ChannelRead, status_code=201)
def create_channel(data: ChannelCreate, db: DbSession):
    return channel_service.create_channel(db, data)


@router.get("", response_model=list[ChannelRead])
def list_channels(
    db: DbSession,
    platform: ChannelPlatform | None = None,
    status: ChannelStatus | None = None,
    q: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return channel_service.list_channels(db, platform, status, q, limit, offset)


@router.get("/{channel_id}", response_model=ChannelRead)
def get_channel(channel_id: uuid.UUID, db: DbSession):
    return channel_service.get_channel(db, channel_id)


@router.patch("/{channel_id}", response_model=ChannelRead)
def update_channel(channel_id: uuid.UUID, data: ChannelUpdate, db: DbSession):
    return channel_service.update_channel(db, channel_id, data)


@router.post("/{channel_id}/archive", response_model=ChannelRead)
def archive_channel(channel_id: uuid.UUID, db: DbSession):
    return channel_service.archive_channel(db, channel_id)
