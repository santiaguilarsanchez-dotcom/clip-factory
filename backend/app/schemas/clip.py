import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import ClipStatus

ASPECT_RATIO_PATTERN = r"^\d{1,2}:\d{1,2}$"


class ClipCreate(BaseModel):
    """Un clip nuevo siempre nace como `candidate`; el cambio de estado va por PATCH."""

    channel_id: uuid.UUID | None = None
    source_id: uuid.UUID
    transcript_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    start_sec: float = Field(ge=0)
    end_sec: float
    editorial_score: float | None = Field(default=None, ge=0, le=100)
    editorial_reason: str | None = None
    output_path: str | None = Field(default=None, max_length=500)
    subtitle_path: str | None = Field(default=None, max_length=500)
    aspect_ratio: str = Field(default="9:16", max_length=16, pattern=ASPECT_RATIO_PATTERN)
    notes: str | None = None
    is_demo: bool = False

    @model_validator(mode="after")
    def _end_after_start(self) -> "ClipCreate":
        if self.end_sec <= self.start_sec:
            raise ValueError("end_sec debe ser mayor que start_sec")
        return self


class ClipUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: uuid.UUID | None = None
    transcript_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_sec: float | None = Field(default=None, ge=0)
    end_sec: float | None = None
    editorial_score: float | None = Field(default=None, ge=0, le=100)
    editorial_reason: str | None = None
    output_path: str | None = Field(default=None, max_length=500)
    subtitle_path: str | None = Field(default=None, max_length=500)
    aspect_ratio: str | None = Field(default=None, max_length=16, pattern=ASPECT_RATIO_PATTERN)
    status: ClipStatus | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _end_after_start(self) -> "ClipUpdate":
        if (
            self.start_sec is not None
            and self.end_sec is not None
            and self.end_sec <= self.start_sec
        ):
            raise ValueError("end_sec debe ser mayor que start_sec")
        return self


class ClipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    channel_id: uuid.UUID | None
    source_id: uuid.UUID
    transcript_id: uuid.UUID | None
    job_id: uuid.UUID | None
    title: str
    start_sec: float
    end_sec: float
    editorial_score: float | None
    editorial_reason: str | None
    output_path: str | None
    subtitle_path: str | None
    aspect_ratio: str
    status: ClipStatus
    notes: str | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime
