import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import ChannelPlatform, ChannelStatus

SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, min_length=1, max_length=120, pattern=SLUG_PATTERN)
    platform: ChannelPlatform
    topic: str = Field(min_length=1, max_length=200)
    language: str = Field(default="es", min_length=2, max_length=10)
    status: ChannelStatus = ChannelStatus.ACTIVE
    editorial_config: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = None
    is_demo: bool = False

    @field_validator("status")
    @classmethod
    def _not_archived(cls, value: ChannelStatus) -> ChannelStatus:
        if value == ChannelStatus.ARCHIVED:
            raise ValueError("Use POST /channels/{id}/archive para archivar")
        return value


class ChannelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    platform: ChannelPlatform | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=200)
    language: str | None = Field(default=None, min_length=2, max_length=10)
    status: ChannelStatus | None = None
    editorial_config: dict[str, Any] | None = None
    notes: str | None = None


class ChannelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    platform: ChannelPlatform
    topic: str
    language: str
    status: ChannelStatus
    editorial_config: dict[str, Any]
    notes: str | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
