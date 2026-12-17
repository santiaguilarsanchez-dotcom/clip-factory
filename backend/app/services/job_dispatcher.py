"""JobDispatcher desacoplado (ADR-002).

- `background`: FastAPI BackgroundTasks (fast, deterministic tests).
- `arq`: real queue on Redis; the worker (`app/worker.py`) does the execution.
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
    """Stable ARQ identifier: avoids duplicate concurrent executions of the same job."""
    return f"{ARQ_JOB_ID_PREFIX}{job_id}"


class JobDispatcher(ABC):
    @abstractmethod
    def dispatch(
        self,
        job_id: uuid.UUID,
        background_tasks: BackgroundTasks,
        task: str = DEMO_TASK,
    ) -> None:
        """Enqueue the execution of a job."""


class BackgroundTaskJobDispatcher(JobDispatcher):
    """Simulate progress and advance to 'candidate'. No FFmpeg, Whisper or external calls."""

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
            raise ServiceUnavailableError(f"'background' mode does not support the task '{task}'")


def _run_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Run a coroutine from synchronous code (with or without an active event loop)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


class ArqJobDispatcher(JobDispatcher):
    """Enqueue the job in Redis for the ARQ worker (`arq app.worker.WorkerSettings`)."""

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
                "Could not enqueue the job: Redis is not responding. "
                "Check that Docker is running and try again."
            ) from exc
        if not queued:
            logger.info("job already queued in arq job_id=%s", job_id)

    async def _enqueue(self, job_id: uuid.UUID, task: str) -> bool:
        # One pool per enqueue: it is not tied to an event loop that may already be closed.
        pool = await create_pool(self._redis_settings)
        try:
            job = await pool.enqueue_job(task, str(job_id), _job_id=arq_job_id(job_id))
        finally:
            await pool.aclose()
        return job is not None  # None: it was already enqueued or running

    def _log_failure(self, job_id: uuid.UUID, exc: Exception) -> None:
        logger.warning("arq enqueue failed error_type=%s", type(exc).__name__)
        try:
            with self._session_factory() as db:
                record_log(
                    db,
                    LogLevel.ERROR,
                    "job.enqueue_failed",
                    "job_dispatcher",
                    "Could not enqueue the job in Redis",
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
    """FastAPI dependency according to JOB_DISPATCHER_MODE (replaceable in tests)."""
    if get_settings().job_dispatcher_mode == "arq":
        return ArqJobDispatcher()
    return BackgroundTaskJobDispatcher()
