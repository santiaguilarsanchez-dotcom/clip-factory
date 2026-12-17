import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import TranscriptStatus


class TranscriptSegment(BaseModel):
    """Structured transcript segment (times in seconds)."""

    model_config = ConfigDict(extra="forbid")

    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str

    @model_validator(mode="after")
    def _end_not_before_start(self) -> "TranscriptSegment":
        if self.end < self.start:
            raise ValueError("end cannot be earlier than start")
        return self


class TranscriptCreate(BaseModel):
    source_id: uuid.UUID
    job_id: uuid.UUID | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)
    model_name: str = Field(min_length=1, max_length=64)
    full_text: str = Field(min_length=1)
    segments: list[TranscriptSegment] = Field(default_factory=list)
    duration_seconds: float | None = Field(default=None, ge=0)
    status: TranscriptStatus = TranscriptStatus.COMPLETED
    is_demo: bool = False


class TranscribeRequest(BaseModel):
    """Optional body of POST /sources/{id}/transcribe."""

    model_config = ConfigDict(extra="forbid")

    channel_id: uuid.UUID | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)
    priority: int = Field(default=5, ge=1, le=10)


class TranscriptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    job_id: uuid.UUID | None
    language: str | None
    model_name: str
    full_text: str
    segments: list[TranscriptSegment]
    duration_seconds: float | None
    status: TranscriptStatus
    is_demo: bool
    created_at: datetime
    updated_at: datetime
