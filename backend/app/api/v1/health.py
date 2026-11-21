"""GET /api/v1/health: verificación en vivo de PostgreSQL, Redis y storage."""

import logging

import redis
from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.core.config import STORAGE_SUBDIRS, get_settings
from app.core.database import engine

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])


def _check_database() -> dict:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("health database check failed error_type=%s", type(exc).__name__)
        return {"status": "error", "detail": "no se pudo consultar PostgreSQL"}


def _check_redis() -> dict:
    settings = get_settings()
    try:
        client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        try:
            client.ping()
        finally:
            client.close()
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("health redis check failed error_type=%s", type(exc).__name__)
        return {"status": "error", "detail": "no se pudo hacer PING a Redis"}


def _check_storage() -> dict:
    root = get_settings().storage_root
    directories = {name: (root / name).is_dir() for name in STORAGE_SUBDIRS}
    ok = all(directories.values())
    return {"status": "ok" if ok else "error", "directories": directories}


@router.get("")
def health() -> dict:
    settings = get_settings()
    checks = {
        "database": _check_database(),
        "redis": _check_redis(),
        "storage": _check_storage(),
    }
    overall = "ok" if all(c["status"] == "ok" for c in checks.values()) else "degraded"
    return {
        "status": overall,
        "version": __version__,
        "environment": settings.app_env,
        "checks": checks,
    }
