import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models import JobStatus, JobType


class JobCreate(BaseModel):
    job_type: JobType
    priority: int = Field(default=5, ge=1, le=10)
    channel_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    input_payload: dict[str, Any] = Field(default_factory=dict)
    is_demo: bool = False


class JobStatusUpdate(BaseModel):
    status: JobStatus
    progress: int | None = Field(default=None, ge=0, le=100)
    error_message: str | None = Field(default=None, max_length=2000)


class JobRead(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    priority: int
    channel_id: uuid.UUID | None
    source_id: uuid.UUID | None
    input_payload: dict[str, Any]
    output_payload: dict[str, Any]
    progress: int
    error_message: str | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
