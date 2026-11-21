"""JobDispatcher desacoplado (ADR-002).

- `background`: BackgroundTasks de FastAPI (pruebas rápidas y deterministas).
- `arq`: cola real sobre Redis; la ejecución la hace el worker (`app/worker.py`).
"""

import asyncio
import logging
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import BackgroundTasks
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import LogLevel
from app.services import job_runner
from app.services.audit import record_log
from app.services.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]

DEMO_TASK = "run_demo_simulation"
TRANSCRIBE_TASK = "run_transcribe_job"
CLIP_RENDER_TASK = "run_clip_render_job"
ARQ_JOB_ID_PREFIX = "clip-factory:"


def arq_job_id(job_id: uuid.UUID) -> str:
    """Identificador ARQ estable: evita ejecuciones concurrentes duplicadas del mismo trabajo."""
    return f"{ARQ_JOB_ID_PREFIX}{job_id}"


class JobDispatcher(ABC):
    @abstractmethod
    def dispatch(
        self,
        job_id: uuid.UUID,
        background_tasks: BackgroundTasks,
        task: str = DEMO_TASK,
    ) -> None:
        """Encola la ejecución de un trabajo."""


class BackgroundTaskJobDispatcher(JobDispatcher):
    """Simula progreso y avanza a 'candidate'. No llama FFmpeg, Whisper ni servicios externos."""

    def __init__(
        self, session_factory: SessionFactory = SessionLocal, step_delay: float = 0.5
    ) -> None:
        self._session_factory = session_factory
        self._step_delay = step_delay

    def dispatch(
        self,
        job_id: uuid.UUID,
        background_tasks: BackgroundTasks,
        task: str = DEMO_TASK,
    ) -> None:
        if task == DEMO_TASK:
            background_tasks.add_task(
                job_runner.execute_demo_simulation, self._session_factory, job_id, self._step_delay
            )
        elif task == TRANSCRIBE_TASK:
            background_tasks.add_task(job_runner.execute_transcribe, self._session_factory, job_id)
        elif task == CLIP_RENDER_TASK:
            background_tasks.add_task(job_runner.execute_clip_render, self._session_factory, job_id)
        else:
            raise ServiceUnavailableError(f"El modo 'background' no soporta la tarea '{task}'")


def _run_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Ejecuta una corrutina desde código síncrono (con o sin bucle de eventos activo)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


class ArqJobDispatcher(JobDispatcher):
    """Encola el trabajo en Redis para el worker ARQ (`arq app.worker.WorkerSettings`)."""

    def __init__(
        self,
        redis_settings: RedisSettings | None = None,
        session_factory: SessionFactory = SessionLocal,
    ) -> None:
        self._redis_settings = redis_settings or get_settings().arq_redis_settings(conn_retries=1)
        self._session_factory = session_factory

    def dispatch(
        self,
        job_id: uuid.UUID,
        background_tasks: BackgroundTasks,
        task: str = DEMO_TASK,
    ) -> None:
        try:
            queued = _run_sync(self._enqueue(job_id, task))
        except (RedisError, OSError, TimeoutError) as exc:
            self._log_failure(job_id, exc)
            raise ServiceUnavailableError(
                "No se pudo encolar el trabajo: Redis no responde. "
                "Verifica que Docker esté en marcha y reintenta."
            ) from exc
        if not queued:
            logger.info("job already queued in arq job_id=%s", job_id)

    async def _enqueue(self, job_id: uuid.UUID, task: str) -> bool:
        # Un pool por encolado: no queda ligado a un bucle de eventos ya cerrado.
        pool = await create_pool(self._redis_settings)
        try:
            job = await pool.enqueue_job(task, str(job_id), _job_id=arq_job_id(job_id))
        finally:
            await pool.aclose()
        return job is not None  # None: ya estaba encolado o en ejecución

    def _log_failure(self, job_id: uuid.UUID, exc: Exception) -> None:
        logger.warning("arq enqueue failed error_type=%s", type(exc).__name__)
        try:
            with self._session_factory() as db:
                record_log(
                    db,
                    LogLevel.ERROR,
                    "job.enqueue_failed",
                    "job_dispatcher",
                    "No se pudo encolar el trabajo en Redis",
                    "processing_job",
                    job_id,
                    {"error_type": type(exc).__name__},
                )
                db.commit()
        except Exception as inner:  # noqa: BLE001
            logger.warning(
                "enqueue failure could not be logged error_type=%s", type(inner).__name__
            )


def get_job_dispatcher() -> JobDispatcher:
    """Dependencia FastAPI según JOB_DISPATCHER_MODE (reemplazable en pruebas)."""
    if get_settings().job_dispatcher_mode == "arq":
        return ArqJobDispatcher()
    return BackgroundTaskJobDispatcher()
