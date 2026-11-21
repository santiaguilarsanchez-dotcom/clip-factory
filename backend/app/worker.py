"""Worker ARQ de CLIP FACTORY.

Arranque en Windows 11 (desde `backend/`):

    .\\.venv\\Scripts\\arq.exe app.worker.WorkerSettings

Los handlers usan SQLAlchemy síncrono: se ejecutan en un hilo (`asyncio.to_thread`) para no
bloquear el bucle de eventos. Cada ejecución abre su propia sesión contra PostgreSQL.
"""

import asyncio
import logging
import sys
import uuid
from typing import Any

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.services import job_runner

logger = logging.getLogger(__name__)

# ARQ escribe flechas Unicode en sus logs; con la salida redirigida (cp1252 en Windows) eso
# provocaba "Logging error". Sustituir los caracteres no codificables evita el ruido.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")

DEMO_STEP_DELAY = 0.5  # segundos entre pasos de la simulación


def _session_factory(ctx: dict[str, Any]):
    return ctx.get("session_factory", SessionLocal)


async def run_demo_simulation(ctx: dict[str, Any], job_id: str) -> None:
    """Simulación segura: progreso 25 -> 60 -> 100 y estado `candidate`."""
    await asyncio.to_thread(
        job_runner.execute_demo_simulation,
        _session_factory(ctx),
        uuid.UUID(job_id),
        ctx.get("step_delay", DEMO_STEP_DELAY),
    )


async def run_transcribe_job(ctx: dict[str, Any], job_id: str) -> None:
    """Stub: la transcripción llega en la Etapa 2.3."""
    await asyncio.to_thread(
        job_runner.execute_not_implemented,
        _session_factory(ctx),
        uuid.UUID(job_id),
        "run_transcribe_job",
    )


async def run_clip_render_job(ctx: dict[str, Any], job_id: str) -> None:
    """Stub: el render de clips llega en la Etapa 2.4."""
    await asyncio.to_thread(
        job_runner.execute_not_implemented,
        _session_factory(ctx),
        uuid.UUID(job_id),
        "run_clip_render_job",
    )


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    logger.info("arq worker started max_jobs=%s", WorkerSettings.max_jobs)


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("arq worker stopped")


class WorkerSettings:
    functions = [run_demo_simulation, run_transcribe_job, run_clip_render_job]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = get_settings().arq_redis_settings()  # solo 127.0.0.1 (validado en Settings)
    max_jobs = 2  # preparado para cargas locales de video/GPU sin saturar VRAM
    job_timeout = 1800  # 30 minutos
    max_tries = 2
    # No conservar resultados: con resultado guardado ARQ rechazaría re-encolar el mismo
    # `_job_id` (p. ej. reintentar un trabajo en error) durante la hora siguiente.
    keep_result = 0
