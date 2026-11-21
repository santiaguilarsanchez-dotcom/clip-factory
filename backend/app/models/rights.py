import enum
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, enum_column

if TYPE_CHECKING:
    from app.models.source import Source


class VerificationStatus(enum.StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    EXPIRED = "expired"
    REVOKED = "revoked"
    AMBIGUOUS = "ambiguous"


class Rights(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "rights"

    holder_name: Mapped[str] = mapped_column(String(200), nullable=False)
    evidence_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_platforms: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    commercial_use_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    restrictions: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        enum_column(VerificationStatus),
        index=True,
        default=VerificationStatus.PENDING,
        server_default=VerificationStatus.PENDING.value,
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True, nullable=False
    )

    sources: Mapped[list["Source"]] = relationship(back_populates="rights")
