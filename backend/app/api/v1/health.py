"""GET /api/v1/health: live check of PostgreSQL, Redis and storage."""

from fastapi import APIRouter

from app import __version__
from app.core.config import get_settings
from app.services import media_service
from app.services.health_service import overall_status, run_health_checks

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health() -> dict:
    checks = run_health_checks()
    return {
        "status": overall_status(checks),
        "version": __version__,
        "environment": get_settings().app_env,
        "job_dispatcher_mode": get_settings().job_dispatcher_mode,
        "checks": checks,
        # Informational: does not affect `status` or `checks` (dashboard contract).
        "tools": media_service.tools_status(),
    }
