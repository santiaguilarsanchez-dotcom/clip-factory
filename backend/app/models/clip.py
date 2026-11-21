import enum
import uuid

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, enum_column


class ClipStatus(enum.StrEnum):
    CANDIDATE = "candidate"
    RENDERING = "rendering"
    REVIEW = "review"
    APPROVED = "approved"
    REJECTED = "rejected"
    ERROR = "error"


class Clip(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint("start_sec >= 0", name="ck_clips_start_sec"),
        CheckConstraint("end_sec > start_sec", name="ck_clips_end_after_start"),
        CheckConstraint(
            "editorial_score >= 0 AND editorial_score <= 100", name="ck_clips_editorial_score"
        ),
    )

    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("channels.id"), index=True, nullable=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id"), index=True, nullable=False
    )
    transcript_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transcripts.id"), index=True, nullable=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_jobs.id"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    editorial_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    editorial_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Rutas relativas a STORAGE_ROOT (nunca absolutas).
    output_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    subtitle_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    aspect_ratio: Mapped[str] = mapped_column(
        String(16), default="9:16", server_default="9:16", nullable=False
    )
    status: Mapped[ClipStatus] = mapped_column(
        enum_column(ClipStatus),
        index=True,
        default=ClipStatus.CANDIDATE,
        server_default=ClipStatus.CANDIDATE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True, nullable=False
    )
