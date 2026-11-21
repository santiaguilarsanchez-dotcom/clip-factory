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
from app.models import (
    Clip,
    ClipStatus,
    JobStatus,
    LogLevel,
    ProcessingJob,
    Transcript,
    TranscriptStatus,
)
from app.schemas.transcript import TranscriptCreate
from app.services import (
    clip_render_service,
    clip_service,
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


def _mark_clip_error(session_factory: SessionFactory, clip_id: uuid.UUID, message: str) -> None:
    try:
        with session_factory() as db:
            clip = db.get(Clip, clip_id)
            if clip is None:
                return
            clip.status = ClipStatus.ERROR
            record_log(
                db,
                LogLevel.ERROR,
                "clip.render_failed",
                COMPONENT,
                message,
                "clip",
                clip_id,
            )
            db.commit()
    except Exception as inner:  # noqa: BLE001
        logger.warning("clip error could not be recorded error_type=%s", type(inner).__name__)


def execute_clip_render(session_factory: SessionFactory, job_id: uuid.UUID) -> None:
    """Renderiza un clip 9:16 (FFmpeg) y lo deja en `review` (revisión humana obligatoria).

    Progreso: 10 (en cola) → 30 (subtítulos listos) → 80 (video renderizado) → 100 (`review`).
    Nunca aprueba ni publica: tanto el clip como el trabajo terminan en `review`.
    """
    clip_uuid: uuid.UUID | None = None
    try:
        with session_factory() as db:
            job = db.get(ProcessingJob, job_id)
            if job is None:
                _skip(db, job_id, "Trabajo no encontrado; se omite el render")
                return
            if job.status != JobStatus.EDITING:
                _skip(db, job_id, f"El trabajo está en '{job.status.value}'; se omite el render")
                return
            raw_clip_id = (job.input_payload or {}).get("clip_id")
            try:
                clip_uuid = uuid.UUID(str(raw_clip_id))
            except ValueError as exc:
                raise BusinessValidationError("El trabajo no tiene un clip_id válido") from exc
            clip = db.get(Clip, clip_uuid)
            if clip is None:
                raise BusinessValidationError("Clip no encontrado")

            started = time.monotonic()
            record_log(
                db,
                LogLevel.INFO,
                "clip.render_started",
                COMPONENT,
                "Render de clip iniciado",
                "clip",
                clip.id,
                {"job_id": str(job_id)},
            )
            db.commit()
            # El permiso pudo cambiar mientras el trabajo esperaba en la cola.
            clip_service.assert_clip_rights(db, clip, clip.channel_id, "Render", ClipStatus.REVIEW)

            source = source_service.get_source(db, clip.source_id)
            if not source.file_path:
                raise BusinessValidationError("La fuente no tiene file_path")
            if not storage.resolve_in_storage(source.file_path).is_file():
                raise BusinessValidationError("El archivo de la fuente no existe en disco")

            srt_text = None
            if clip.transcript_id is not None:
                transcript = db.get(Transcript, clip.transcript_id)
                if transcript is not None:
                    srt_text = clip_render_service.generate_clip_srt(
                        transcript.segments, clip.start_sec, clip.end_sec
                    )
            job_service.set_progress(db, job_id, 30)

            result = clip_render_service.render_clip_video(
                str(clip.id),
                str(job_id),
                source.file_path,
                clip.start_sec,
                clip.end_sec,
                srt_text or None,
            )
            job_service.set_progress(db, job_id, 80)

            clip.output_path = result["output_rel_path"]
            clip.subtitle_path = result["subtitle_rel_path"]
            clip.status = ClipStatus.REVIEW
            summary = {
                "clip_id": str(clip.id),
                "output_path": result["output_rel_path"],
                "subtitle_path": result["subtitle_rel_path"],
                "encoder_used": result["encoder_used"],
                "file_size_bytes": result["file_size_bytes"],
                "duration_seconds": result["duration_seconds"],
                "has_audio": result["has_audio"],
                "has_subtitles": result["has_subtitles"],
            }
            record_log(
                db,
                LogLevel.INFO,
                "clip.render_completed",
                COMPONENT,
                "Clip renderizado; pendiente de revisión humana",
                "clip",
                clip.id,
                {**summary, "elapsed_seconds": round(time.monotonic() - started, 2)},
            )
            db.commit()
            job_service.transition_job(
                db,
                job_id,
                JobStatus.REVIEW,
                progress=100,
                mark_completed=True,
                output_payload=summary,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("clip render failed error_type=%s", type(exc).__name__)
        _mark_failed(session_factory, job_id, exc)
        if clip_uuid is not None:
            _mark_clip_error(session_factory, clip_uuid, _failure_message(exc))
