import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit
from app.models import LogLevel
from app.schemas.log import SystemLogRead
from app.services import overview_service

router = APIRouter(prefix="/logs", tags=["logs"])


@router.get("", response_model=list[SystemLogRead])
def list_logs(
    db: DbSession,
    level: LogLevel | None = None,
    component: str | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    limit: Limit = 100,
):
    return overview_service.list_logs(db, level, component, entity_type, entity_id, limit)
