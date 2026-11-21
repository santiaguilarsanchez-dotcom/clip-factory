import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, enum_column

if TYPE_CHECKING:
    from app.models.rights import Rights


class SourceType(enum.StrEnum):
    LOCAL_FILE = "local_file"
    CREATOR_DELIVERY = "creator_delivery"
    AUTHORIZED_URL = "authorized_url"
    DEMO = "demo"


class SourceStatus(enum.StrEnum):
    REGISTERED = "registered"
    VERIFIED = "verified"
    BLOCKED = "blocked"
    ARCHIVED = "archived"


class Source(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sources"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(
        enum_column(SourceType), index=True, nullable=False
    )
    creator_name: Mapped[str] = mapped_column(String(200), nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    allowed_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    sha256_checksum: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SourceStatus] = mapped_column(
        enum_column(SourceStatus),
        index=True,
        default=SourceStatus.REGISTERED,
        server_default=SourceStatus.REGISTERED.value,
    )
    rights_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rights.id"), index=True, nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True, nullable=False
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rights: Mapped["Rights | None"] = relationship(back_populates="sources")
