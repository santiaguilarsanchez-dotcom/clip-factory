from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas.overview import OverviewResponse
from app.schemas.settings import AppSettingsPublic
from app.services import overview_service

router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=OverviewResponse)
def overview(db: DbSession):
    return overview_service.get_overview(db)


@router.get("/settings", response_model=AppSettingsPublic)
def public_settings():
    return overview_service.get_public_settings()
