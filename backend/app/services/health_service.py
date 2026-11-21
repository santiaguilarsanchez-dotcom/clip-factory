"""Verificaciones en vivo de dependencias (usadas por /health y /overview)."""

import logging
from typing import Any

import redis
from sqlalchemy import text

from app.core.config import STORAGE_SUBDIRS, get_settings
from app.core.database import engine

logger = logging.getLogger(__name__)


def check_database() -> dict[str, Any]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("health database check failed error_type=%s", type(exc).__name__)
        return {"status": "error", "detail": "no se pudo consultar PostgreSQL"}


def check_redis() -> dict[str, Any]:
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


def check_storage() -> dict[str, Any]:
    root = get_settings().storage_root
    directories = {name: (root / name).is_dir() for name in STORAGE_SUBDIRS}
    ok = all(directories.values())
    return {"status": "ok" if ok else "error", "directories": directories}


def run_health_checks() -> dict[str, dict[str, Any]]:
    return {
        "database": check_database(),
        "redis": check_redis(),
        "storage": check_storage(),
    }


def overall_status(checks: dict[str, dict[str, Any]]) -> str:
    return "ok" if all(c["status"] == "ok" for c in checks.values()) else "degraded"
