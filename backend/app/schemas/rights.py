import uuid
from datetime import datetime

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.models import ChannelPlatform, VerificationStatus

_PLATFORMS = {p.value for p in ChannelPlatform}


def _check_platforms(value: list[str] | None) -> list[str] | None:
    if value is None:
        return value
    invalid = [p for p in value if p not in _PLATFORMS]
    if invalid:
        raise ValueError(f"Plataformas no válidas: {invalid}. Permitidas: {sorted(_PLATFORMS)}")
    return value


class RightsCreate(BaseModel):
    holder_name: str = Field(min_length=1, max_length=200)
    evidence_ref: str = Field(min_length=1, max_length=500)
    scope: str = Field(min_length=1)
    allowed_platforms: list[str] = Field(default_factory=list)
    commercial_use_allowed: bool | None = None
    restrictions: str | None = None
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    verification_status: VerificationStatus = VerificationStatus.PENDING
    is_demo: bool = False

    _platforms = field_validator("allowed_platforms")(_check_platforms)

    @model_validator(mode="after")
    def _dates(self) -> "RightsCreate":
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("valid_until no puede ser anterior a valid_from")
        return self


class RightsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    holder_name: str | None = Field(default=None, min_length=1, max_length=200)
    evidence_ref: str | None = Field(default=None, min_length=1, max_length=500)
    scope: str | None = Field(default=None, min_length=1)
    allowed_platforms: list[str] | None = None
    commercial_use_allowed: bool | None = None
    restrictions: str | None = None
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    verification_status: VerificationStatus | None = None

    _platforms = field_validator("allowed_platforms")(_check_platforms)


class RightsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    holder_name: str
    evidence_ref: str
    scope: str
    allowed_platforms: list[str]
    commercial_use_allowed: bool | None
    restrictions: str | None
    valid_from: datetime | None
    valid_until: datetime | None
    verification_status: VerificationStatus
    is_demo: bool
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_currently_valid(self) -> bool:
        from app.services.rights_service import is_rights_valid

        return is_rights_valid(self)[0]
