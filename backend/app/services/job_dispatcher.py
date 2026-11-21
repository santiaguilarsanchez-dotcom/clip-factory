"""JobDispatcher desacoplado (ADR-002).

Fase 1: BackgroundTasks de FastAPI con una simulación segura. Fase 2: ARQ o Celery
implementarán la misma interfaz sin cambiar la lógica de negocio.
"""

import logging
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractContextManager

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import JobStatus
from app.services import job_service

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]


class JobDispatcher(ABC):
    @abstractmethod
    def dispatch(self, job_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
        """Encola la ejecución de un trabajo."""


class BackgroundTaskJobDispatcher(JobDispatcher):
    """Simula progreso y avanza a 'candidate'. No llama FFmpeg, Whisper ni servicios externos."""

    PROGRESS_STEPS = (40, 70)

    def __init__(
        self, session_factory: SessionFactory = SessionLocal, step_delay: float = 0.5
    ) -> None:
        self._session_factory = session_factory
        self._step_delay = step_delay

    def dispatch(self, job_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
        background_tasks.add_task(self._run, job_id)

    def _run(self, job_id: uuid.UUID) -> None:
        try:
            with self._session_factory() as db:
                for progress in self.PROGRESS_STEPS:
                    time.sleep(self._step_delay)
                    job_service.set_progress(db, job_id, progress)
                time.sleep(self._step_delay)
                job_service.transition_job(db, job_id, JobStatus.CANDIDATE, progress=100)
        except Exception as exc:  # noqa: BLE001
            logger.warning("job simulation failed error_type=%s", type(exc).__name__)
            self._mark_error(job_id)

    def _mark_error(self, job_id: uuid.UUID) -> None:
        try:
            with self._session_factory() as db:
                job_service.transition_job(
                    db, job_id, JobStatus.ERROR, error_message="Fallo en la simulación"
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("job error marking failed error_type=%s", type(exc).__name__)


def get_job_dispatcher() -> JobDispatcher:
    """Dependencia FastAPI (reemplazable en pruebas y en Fase 2)."""
    return BackgroundTaskJobDispatcher()
