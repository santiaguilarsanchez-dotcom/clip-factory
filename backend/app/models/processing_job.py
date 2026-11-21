import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, enum_column


class JobType(enum.StrEnum):
    INGEST_CHECK = "ingest_check"
    RIGHTS_AUDIT = "rights_audit"
    DEMO_PIPELINE = "demo_pipeline"
    TRANSCRIBE = "transcribe"
    CLIP_RENDER = "clip_render"
    OTHER = "other"


class JobStatus(enum.StrEnum):
    RECEIVED = "received"
    ANALYZING = "analyzing"
    CANDIDATE = "candidate"
    EDITING = "editing"
    REVIEW = "review"
    APPROVED = "approved"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    REJECTED = "rejected"
    ERROR = "error"


class ProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_processing_jobs_progress"),
    )

    job_type: Mapped[JobType] = mapped_column(enum_column(JobType), index=True, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus),
        index=True,
        default=JobStatus.RECEIVED,
        server_default=JobStatus.RECEIVED.value,
    )
    priority: Mapped[int] = mapped_column(Integer, default=5, server_default=text("5"))
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("channels.id"), index=True, nullable=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id"), index=True, nullable=True
    )
    input_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    output_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
