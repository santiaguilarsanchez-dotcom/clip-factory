import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.models import SourceStatus, SourceType, VerificationStatus


class RightsSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    holder_name: str
    verification_status: VerificationStatus
    valid_from: datetime | None
    valid_until: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_currently_valid(self) -> bool:
        from app.services.rights_service import is_rights_valid

        return is_rights_valid(self)[0]


class AuthorizationState(BaseModel):
    authorized: bool
    reason: str


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    source_type: SourceType
    creator_name: str = Field(min_length=1, max_length=200)
    file_path: str | None = Field(default=None, max_length=1000)
    allowed_url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://\S+$")
    description: str | None = None
    status: SourceStatus = SourceStatus.REGISTERED
    rights_id: uuid.UUID | None = None
    is_demo: bool = False


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    source_type: SourceType | None = None
    creator_name: str | None = Field(default=None, min_length=1, max_length=200)
    file_path: str | None = Field(default=None, max_length=1000)
    allowed_url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://\S+$")
    description: str | None = None
    status: SourceStatus | None = None
    rights_id: uuid.UUID | None = None


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    source_type: SourceType
    creator_name: str
    file_path: str | None
    allowed_url: str | None
    sha256_checksum: str | None
    file_size_bytes: int | None
    description: str | None
    status: SourceStatus
    rights_id: uuid.UUID | None
    rights: RightsSummary | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def effective_authorization(self) -> AuthorizationState:
        from app.services.source_service import source_authorization

        authorized, reason = source_authorization(self)
        return AuthorizationState(authorized=authorized, reason=reason)
