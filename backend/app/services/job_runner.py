"""Ejecución de trabajos, compartida por los dispatchers y el worker ARQ.

Cada función abre su propia sesión (los workers no comparten sesión con la API), registra
inicio, fin o error en `system_logs` y nunca propaga excepciones: un fallo deja el trabajo
en `error` con un mensaje claro.
"""

import logging
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

from sqlalchemy.orm import Session

from app.models import JobStatus, LogLevel, ProcessingJob
from app.services import job_service
from app.services.audit import record_log
from app.services.errors import AppError

logger = logging.getLogger(__name__)

COMPONENT = "job_runner"
SessionFactory = Callable[[], AbstractContextManager[Session]]

DEMO_PROGRESS_STEPS = (25, 60)
NOT_IMPLEMENTED_MESSAGE = "Handler not implemented yet (scheduled for Stage 2.3/2.4)"


def _failure_message(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    return f"Fallo inesperado en la ejecución del trabajo ({type(exc).__name__})"


def _skip(db: Session, job_id: uuid.UUID, reason: str) -> None:
    record_log(
        db,
        LogLevel.WARNING,
        "job.run_skipped",
        COMPONENT,
        reason,
        "processing_job",
        job_id,
    )
    db.commit()


def _mark_failed(session_factory: SessionFactory, job_id: uuid.UUID, exc: Exception) -> None:
    message = _failure_message(exc)
    try:
        with session_factory() as db:
            record_log(
                db,
                LogLevel.ERROR,
                "job.run_failed",
                COMPONENT,
                message,
                "processing_job",
                job_id,
                {"error_type": type(exc).__name__},
            )
            db.commit()
            try:
                job_service.transition_job(db, job_id, JobStatus.ERROR, error_message=message)
            except AppError:
                pass  # el trabajo ya no admite 'error' (p. ej. estado terminal): solo queda el log
    except Exception as inner:  # noqa: BLE001
        logger.warning("job failure could not be recorded error_type=%s", type(inner).__name__)


def execute_demo_simulation(
    session_factory: SessionFactory,
    job_id: uuid.UUID,
    step_delay: float = 0.0,
) -> None:
    """Simulación segura: progreso 25 → 60 → 100 y estado `candidate` (sin FFmpeg ni Whisper)."""
    try:
        with session_factory() as db:
            job = db.get(ProcessingJob, job_id)
            if job is None:
                _skip(db, job_id, "Trabajo no encontrado; se omite la ejecución")
                return
            if job.status not in (JobStatus.RECEIVED, JobStatus.ANALYZING):
                _skip(db, job_id, f"El trabajo está en '{job.status.value}'; se omite la ejecución")
                return
            record_log(
                db,
                LogLevel.INFO,
                "job.run_started",
                COMPONENT,
                "Ejecución de simulación iniciada",
                "processing_job",
                job_id,
            )
            db.commit()
            if job.status == JobStatus.RECEIVED:
                job_service.transition_job(db, job_id, JobStatus.ANALYZING, progress=10)
            for progress in DEMO_PROGRESS_STEPS:
                time.sleep(step_delay)
                job_service.set_progress(db, job_id, progress)
            time.sleep(step_delay)
            job_service.transition_job(
                db, job_id, JobStatus.CANDIDATE, progress=100, mark_completed=True
            )
            record_log(
                db,
                LogLevel.INFO,
                "job.run_completed",
                COMPONENT,
                "Ejecución de simulación completada",
                "processing_job",
                job_id,
            )
            db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("job run failed error_type=%s", type(exc).__name__)
        _mark_failed(session_factory, job_id, exc)


def execute_not_implemented(
    session_factory: SessionFactory, job_id: uuid.UUID, handler: str
) -> None:
    """Stub de handlers futuros: deja el trabajo en `error` con un mensaje claro."""
    try:
        with session_factory() as db:
            record_log(
                db,
                LogLevel.WARNING,
                "job.handler_not_implemented",
                COMPONENT,
                f"{handler}: {NOT_IMPLEMENTED_MESSAGE}",
                "processing_job",
                job_id,
                {"handler": handler},
            )
            db.commit()
            if db.get(ProcessingJob, job_id) is None:
                return
            try:
                job_service.transition_job(
                    db, job_id, JobStatus.ERROR, error_message=NOT_IMPLEMENTED_MESSAGE
                )
            except AppError:
                pass  # estado que no admite 'error': queda solo el log
    except Exception as exc:  # noqa: BLE001
        logger.warning("stub handler failed error_type=%s", type(exc).__name__)
