"""Channel service: CRUD, soft archiving, filters and auditing."""

import re
import unicodedata
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Channel, ChannelPlatform, ChannelStatus, LogLevel
from app.schemas.channel import ChannelCreate, ChannelUpdate
from app.services.audit import record_log
from app.services.common import apply_update, utcnow
from app.services.errors import ConflictError, NotFoundError

COMPONENT = "channel_service"


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug or "channel"


def get_channel(db: Session, channel_id: uuid.UUID) -> Channel:
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise NotFoundError("Channel not found")
    return channel


def list_channels(
    db: Session,
    platform: ChannelPlatform | None = None,
    status: ChannelStatus | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Channel]:
    stmt = select(Channel).order_by(Channel.created_at.desc())
    if platform is not None:
        stmt = stmt.where(Channel.platform == platform)
    if status is not None:
        stmt = stmt.where(Channel.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(Channel.name.ilike(like), Channel.slug.ilike(like), Channel.topic.ilike(like))
        )
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def create_channel(db: Session, data: ChannelCreate) -> Channel:
    values = data.model_dump()
    values["slug"] = values["slug"] or slugify(data.name)
    if db.scalar(select(Channel.id).where(Channel.slug == values["slug"])):
        raise ConflictError(f"A channel with slug '{values['slug']}' already exists")
    channel = Channel(**values)
    db.add(channel)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "channel.created",
        COMPONENT,
        "Channel created",
        "channel",
        channel.id,
        {"slug": channel.slug, "platform": channel.platform.value},
    )
    db.commit()
    db.refresh(channel)
    return channel


def update_channel(db: Session, channel_id: uuid.UUID, data: ChannelUpdate) -> Channel:
    channel = get_channel(db, channel_id)
    changed = apply_update(channel, data.model_dump(exclude_unset=True), nullable={"notes"})
    if "status" in changed:
        channel.archived_at = utcnow() if channel.status == ChannelStatus.ARCHIVED else None
    record_log(
        db,
        LogLevel.INFO,
        "channel.updated",
        COMPONENT,
        "Channel updated",
        "channel",
        channel.id,
        {"changed_fields": changed},
    )
    db.commit()
    db.refresh(channel)
    return channel


def archive_channel(db: Session, channel_id: uuid.UUID) -> Channel:
    channel = get_channel(db, channel_id)
    if channel.status == ChannelStatus.ARCHIVED:
        raise ConflictError("The channel is already archived")
    channel.status = ChannelStatus.ARCHIVED
    channel.archived_at = utcnow()
    record_log(
        db, LogLevel.INFO, "channel.archived", COMPONENT, "Channel archived", "channel", channel.id
    )
    db.commit()
    db.refresh(channel)
    return channel
