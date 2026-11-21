import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit, Offset
from app.models import VerificationStatus
from app.schemas.rights import RightsCreate, RightsRead, RightsUpdate
from app.services import rights_service

router = APIRouter(prefix="/rights", tags=["rights"])


@router.post("", response_model=RightsRead, status_code=201)
def create_rights(data: RightsCreate, db: DbSession):
    return rights_service.create_rights(db, data)


@router.get("", response_model=list[RightsRead])
def list_rights(
    db: DbSession,
    verification_status: VerificationStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return rights_service.list_rights(db, verification_status, limit, offset)


@router.get("/{rights_id}", response_model=RightsRead)
def get_rights(rights_id: uuid.UUID, db: DbSession):
    return rights_service.get_rights(db, rights_id)


@router.patch("/{rights_id}", response_model=RightsRead)
def update_rights(rights_id: uuid.UUID, data: RightsUpdate, db: DbSession):
    return rights_service.update_rights(db, rights_id, data)
