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

from app.core.config import get_settings
from app.models import JobStatus, LogLevel, ProcessingJob, TranscriptStatus
from app.schemas.transcript import TranscriptCreate
from app.services import (
    job_service,
    media_service,
    source_service,
    storage,
    transcript_service,
    transcription_service,
)
from app.services.audit import record_log
from app.services.errors import AppError, BusinessValidationError

logger = logging.getLogger(__name__)

COMPONENT = "job_runner"
SessionFactory = Callable[[], AbstractContextManager[Session]]

DEMO_PROGRESS_STEPS = (25, 60)
NOT_IMPLEMENTED_MESSAGE = "Handler not implemented yet (scheduled for Stage 2.4)"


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


def execute_transcribe(session_factory: SessionFactory, job_id: uuid.UUID) -> None:
    """Extrae el audio (ffmpeg), transcribe (faster-whisper) y guarda el `Transcript`.

    Progreso: 10 (en cola) → 30 (audio extraído) → 75 (transcrito) → 100 (`candidate`).
    El WAV temporal de `storage/processing/` se elimina siempre.
    """
    wav_path = None
    try:
        with session_factory() as db:
            job = db.get(ProcessingJob, job_id)
            if job is None:
                _skip(db, job_id, "Trabajo no encontrado; se omite la transcripción")
                return
            if job.status not in (JobStatus.RECEIVED, JobStatus.ANALYZING):
                _skip(db, job_id, f"El trabajo está en '{job.status.value}'; se omite")
                return

            settings = get_settings()
            started = time.monotonic()
            record_log(
                db,
                LogLevel.INFO,
                "transcribe.started",
                COMPONENT,
                "Transcripción iniciada",
                "processing_job",
                job_id,
                {"model": settings.whisper_model, "device": settings.whisper_device},
            )
            db.commit()
            if job.status == JobStatus.RECEIVED:
                job_service.transition_job(db, job_id, JobStatus.ANALYZING, progress=10)
            else:  # el permiso pudo cambiar desde que se encoló
                job_service.assert_job_rights(db, job, JobStatus.ANALYZING)

            if job.source_id is None:
                raise BusinessValidationError("El trabajo de transcripción no tiene fuente")
            source = source_service.get_source(db, job.source_id)
            if not source.file_path:
                raise BusinessValidationError("La fuente no tiene file_path")
            source_file = storage.resolve_in_storage(source.file_path)
            if not source_file.is_file():
                raise BusinessValidationError("El archivo de la fuente no existe en disco")

            wav_path = storage.resolve_in_storage(f"processing/{job_id}.wav")
            media_service.extract_audio_wav(source_file, wav_path)
            job_service.set_progress(db, job_id, 30)

            language = (job.input_payload or {}).get("language")
            result = transcription_service.transcribe_audio(
                wav_path,
                settings.whisper_model,
                settings.whisper_device,
                settings.whisper_compute_type,
                language,
            )
            job_service.set_progress(db, job_id, 75)
            if not result["full_text"]:
                raise BusinessValidationError("No se detectó voz en el audio")

            transcript = transcript_service.create_transcript(
                db,
                TranscriptCreate(
                    source_id=source.id,
                    job_id=job_id,
                    language=result["language"],
                    model_name=result["model_name"],
                    full_text=result["full_text"],
                    segments=result["segments"],
                    duration_seconds=result["duration_seconds"],
                    status=TranscriptStatus.COMPLETED,
                    is_demo=source.is_demo,
                ),
            )
            summary = {
                "transcript_id": str(transcript.id),
                "device_used": result["device_used"],
                "compute_type_used": result["compute_type_used"],
                "language": result["language"],
                "segments_count": len(result["segments"]),
                "duration_seconds": result["duration_seconds"],
                "model_name": result["model_name"],
            }
            job_service.transition_job(
                db,
                job_id,
                JobStatus.CANDIDATE,
                progress=100,
                mark_completed=True,
                output_payload=summary,
            )
            record_log(
                db,
                LogLevel.INFO,
                "transcribe.completed",
                COMPONENT,
                "Transcripción completada",
                "processing_job",
                job_id,
                {**summary, "elapsed_seconds": round(time.monotonic() - started, 2)},
            )
            db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("transcribe job failed error_type=%s", type(exc).__name__)
        _mark_failed(session_factory, job_id, exc)
    finally:
        if wav_path is not None:
            wav_path.unlink(missing_ok=True)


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
