"""Servidor MCP local de CLIP FACTORY (transporte stdio, sin puertos abiertos).

Arranque:  python -m app.mcp_server   (lo lanza Claude Desktop; ver docs/SETUP.md)

LÍMITES DE SEGURIDAD (duros, por diseño):
  * NO hay herramientas para aprobar clips, publicar, crear/editar/revocar `Rights`, borrar
    registros ni leer o escribir archivos arbitrarios. Aprobar es solo humano (Dashboard).
  * Toda operación pasa por `app/services/` (mismas validaciones y guardián de derechos y
    plataforma que la API); nunca hay SQL directo aquí.
  * Las escrituras y los bloqueos se auditan en `system_logs` con `component="mcp"`.
  * En stdio, stdout es el canal del protocolo JSON-RPC: los logs van SIEMPRE a stderr.
"""

import logging
import sys
import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

from fastapi import BackgroundTasks
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.models import (
    ChannelPlatform,
    ChannelStatus,
    ClipStatus,
    JobStatus,
    LogLevel,
    SourceStatus,
)
from app.schemas.channel import ChannelRead
from app.schemas.clip import ClipCreate, ClipRead
from app.schemas.job import JobRead
from app.schemas.log import SystemLogRead
from app.schemas.source import SourceRead
from app.schemas.transcript import TranscribeRequest, TranscriptRead
from app.services import (
    channel_service,
    clip_render_job_service,
    clip_service,
    job_service,
    media_service,
    overview_service,
    source_service,
    transcribe_job_service,
    transcript_service,
)
from app.services.audit import record_log
from app.services.errors import AppError, ConflictError
from app.services.job_dispatcher import ArqJobDispatcher, JobDispatcher, get_job_dispatcher

logger = logging.getLogger(__name__)

COMPONENT = "mcp"
LIST_LIMIT = 200
PREVIEW_CHARS = 200
TIME_TOLERANCE_SECONDS = 0.5

# Reemplazable en pruebas (sesión transaccional) sin tocar las herramientas.
session_factory = SessionLocal

INSTRUCTIONS = (
    "CLIP FACTORY: pipeline local de clips verticales a partir de contenido propio o autorizado. "
    "Puedes consultar canales, fuentes, transcripciones, clips, trabajos y logs; proponer clips "
    "candidatos (siempre en estado 'candidate'); y encolar transcripciones y renders. "
    "NO puedes aprobar ni publicar clips, ni gestionar derechos (Rights): eso lo hace una "
    "persona en el Dashboard. Todo clip renderizado queda en 'review' hasta esa aprobación."
)

mcp = MCPServer("clip-factory", instructions=INSTRUCTIONS)


# --- utilidades ----------------------------------------------------------------------------
def _open() -> AbstractContextManager[Session]:
    return session_factory()


@contextmanager
def _tool_errors() -> Iterator[None]:
    """Convierte errores de negocio y de validación en errores de herramienta legibles."""
    try:
        yield
    except ToolError:
        raise
    except AppError as exc:
        raise ToolError(exc.message) from exc
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        raise ToolError(f"Datos no válidos: {details}") from exc


def _uuid(value: str | None, label: str) -> uuid.UUID | None:
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ToolError(f"{label} no es un UUID válido") from exc


def _enum(enum_cls: type, value: str | None, label: str):
    if value is None or value == "":
        return None
    try:
        return enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise ToolError(f"{label} no válido: {value!r}. Valores permitidos: {allowed}") from exc


def _audit(
    db: Session,
    level: LogLevel,
    event: str,
    message: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_log(
        db,
        level,
        event,
        COMPONENT,
        message,
        entity_type,
        entity_id,
        {"via": "mcp", **(metadata or {})},
    )
    db.commit()


def _dispatcher() -> JobDispatcher:
    """Dispatcher ARQ obligatorio: el servidor MCP no tiene bucle de BackgroundTasks."""
    dispatcher = get_job_dispatcher()
    if not isinstance(dispatcher, ArqJobDispatcher):
        raise ToolError(
            "El servidor MCP requiere JOB_DISPATCHER_MODE=arq (Redis y worker ARQ en marcha)"
        )
    return dispatcher


# --- herramientas de lectura (datos no sensibles) --------------------------------------------
@mcp.tool()
def get_system_overview() -> dict[str, Any]:
    """Resumen del sistema: salud, canales, fuentes, trabajos, clips y últimos logs."""
    with _tool_errors(), _open() as db:
        data = overview_service.get_overview(db).model_dump(mode="json")
        data["clips_by_status"] = clip_service.count_clips_by_status(db)
        settings = get_settings()
        tools = media_service.tools_status()
        data["pipeline"] = {
            "job_dispatcher_mode": settings.job_dispatcher_mode,
            "ffmpeg_available": tools["ffmpeg"]["available"],
            "whisper_model": settings.whisper_model,
            "whisper_device": settings.whisper_device,
            "video_encoder": settings.ffmpeg_video_encoder,
        }
        return data


@mcp.tool()
def list_channels(status: str | None = None, platform: str | None = None) -> list[dict[str, Any]]:
    """Lista canales. Filtros opcionales: status (active, paused, archived) y platform."""
    with _tool_errors(), _open() as db:
        channels = channel_service.list_channels(
            db,
            platform=_enum(ChannelPlatform, platform, "platform"),
            status=_enum(ChannelStatus, status, "status"),
            limit=LIST_LIMIT,
        )
        return [ChannelRead.model_validate(c).model_dump(mode="json") for c in channels]


@mcp.tool()
def list_sources(status: str | None = None) -> list[dict[str, Any]]:
    """Lista fuentes con su estado efectivo de autorización (Rights). Filtro: status."""
    with _tool_errors(), _open() as db:
        sources = source_service.list_sources(
            db, status=_enum(SourceStatus, status, "status"), limit=LIST_LIMIT
        )
        return [SourceRead.model_validate(s).model_dump(mode="json") for s in sources]


@mcp.tool()
def list_transcripts(source_id: str | None = None) -> list[dict[str, Any]]:
    """Resumen de transcripciones (sin el texto completo; usa get_transcript para eso)."""
    with _tool_errors(), _open() as db:
        transcripts = transcript_service.list_transcripts(
            db, source_id=_uuid(source_id, "source_id"), limit=LIST_LIMIT
        )
        return [
            {
                "id": str(t.id),
                "source_id": str(t.source_id),
                "job_id": str(t.job_id) if t.job_id else None,
                "language": t.language,
                "model_name": t.model_name,
                "duration_seconds": t.duration_seconds,
                "status": t.status.value,
                "segments_count": len(t.segments or []),
                "text_preview": t.full_text[:PREVIEW_CHARS],
                "created_at": t.created_at.isoformat(),
            }
            for t in transcripts
        ]


@mcp.tool()
def get_transcript(transcript_id: str) -> dict[str, Any]:
    """Transcripción completa: texto y segmentos {start, end, text} en segundos."""
    with _tool_errors(), _open() as db:
        transcript = transcript_service.get_transcript(db, _uuid(transcript_id, "transcript_id"))
        return TranscriptRead.model_validate(transcript).model_dump(mode="json")


@mcp.tool()
def list_clips(
    status: str | None = None, source_id: str | None = None, channel_id: str | None = None
) -> list[dict[str, Any]]:
    """Lista clips. Filtros opcionales: status (candidate, review...), source_id, channel_id."""
    with _tool_errors(), _open() as db:
        clips = clip_service.list_clips(
            db,
            channel_id=_uuid(channel_id, "channel_id"),
            source_id=_uuid(source_id, "source_id"),
            status=_enum(ClipStatus, status, "status"),
            limit=LIST_LIMIT,
        )
        return [ClipRead.model_validate(c).model_dump(mode="json") for c in clips]


@mcp.tool()
def list_jobs(status: str | None = None) -> list[dict[str, Any]]:
    """Lista trabajos de procesamiento. Filtro opcional: status."""
    with _tool_errors(), _open() as db:
        jobs = job_service.list_jobs(
            db, status=_enum(JobStatus, status, "status"), limit=LIST_LIMIT
        )
        return [JobRead.model_validate(j).model_dump(mode="json") for j in jobs]


@mcp.tool()
def list_recent_logs(limit: int = 20, level: str | None = None) -> list[dict[str, Any]]:
    """Últimos registros de auditoría (máx. 100). Filtro opcional: level (info, warning...)."""
    with _tool_errors(), _open() as db:
        logs = overview_service.list_logs(
            db, level=_enum(LogLevel, level, "level"), limit=max(1, min(int(limit), 100))
        )
        return [SystemLogRead.model_validate(entry).model_dump(mode="json") for entry in logs]


# --- herramientas controladas de escritura (auditadas con component="mcp") ----------------------
@mcp.tool()
def propose_clip_candidate(
    source_id: str,
    title: str,
    start_sec: float,
    end_sec: float,
    channel_id: str | None = None,
    transcript_id: str | None = None,
    editorial_score: float | None = None,
    editorial_reason: str | None = None,
) -> dict[str, Any]:
    """Propone un clip. Siempre se crea en estado 'candidate'; un humano decide el resto.

    Valida tiempos (end_sec > start_sec) y que la transcripción pertenezca a la fuente.
    """
    with _tool_errors(), _open() as db:
        data = ClipCreate(
            source_id=_uuid(source_id, "source_id"),
            channel_id=_uuid(channel_id, "channel_id"),
            transcript_id=_uuid(transcript_id, "transcript_id"),
            title=title,
            start_sec=start_sec,
            end_sec=end_sec,
            editorial_score=editorial_score,
            editorial_reason=editorial_reason,
        )
        if data.transcript_id is not None:
            transcript = transcript_service.get_transcript(db, data.transcript_id)
            limit = transcript.duration_seconds
            if limit is not None and data.end_sec > limit + TIME_TOLERANCE_SECONDS:
                raise ToolError(
                    f"end_sec ({data.end_sec}) supera la duración de la transcripción ({limit} s)"
                )
        clip = clip_service.create_clip(db, data)
        _audit(
            db,
            LogLevel.INFO,
            "mcp.clip_proposed",
            "Clip candidato propuesto desde MCP",
            "clip",
            clip.id,
            {
                "source_id": str(clip.source_id),
                "transcript_id": str(clip.transcript_id) if clip.transcript_id else None,
                "start_sec": clip.start_sec,
                "end_sec": clip.end_sec,
                "editorial_score": clip.editorial_score,
            },
        )
        return ClipRead.model_validate(clip).model_dump(mode="json")


@mcp.tool()
def enqueue_transcription(
    source_id: str, channel_id: str | None = None, language: str | None = None
) -> dict[str, Any]:
    """Encola la transcripción local de una fuente (mismo guardián de derechos que la API).

    Falla sin encolar si faltan derechos, están vencidos o la plataforma no está permitida.
    """
    with _tool_errors(), _open() as db:
        sid = _uuid(source_id, "source_id")
        request = TranscribeRequest(channel_id=_uuid(channel_id, "channel_id"), language=language)
        dispatcher = _dispatcher()
        try:
            job = transcribe_job_service.request_transcription(
                db, sid, request, dispatcher, BackgroundTasks()
            )
        except AppError as exc:
            _audit_failure(db, "transcription", exc, "source", sid)
            raise
        _audit(
            db,
            LogLevel.INFO,
            "mcp.transcription_enqueued",
            "Transcripción encolada desde MCP",
            "processing_job",
            job.id,
            {"source_id": str(sid), "task": "run_transcribe_job"},
        )
        return {
            "job": JobRead.model_validate(job).model_dump(mode="json"),
            "note": "Encolado en ARQ; el worker lo procesará y dejará un Transcript.",
        }


@mcp.tool()
def enqueue_clip_render(clip_id: str) -> dict[str, Any]:
    """Encola el render 9:16 de un clip (mismo guardián de derechos que la API).

    El clip termina SIEMPRE en 'review': aprobarlo es una decisión humana en el Dashboard.
    """
    with _tool_errors(), _open() as db:
        cid = _uuid(clip_id, "clip_id")
        dispatcher = _dispatcher()
        try:
            job = clip_render_job_service.request_render(db, cid, dispatcher, BackgroundTasks())
        except AppError as exc:
            _audit_failure(db, "clip_render", exc, "clip", cid)
            raise
        _audit(
            db,
            LogLevel.INFO,
            "mcp.clip_render_enqueued",
            "Render de clip encolado desde MCP",
            "processing_job",
            job.id,
            {"clip_id": str(cid), "task": "run_clip_render_job"},
        )
        return {
            "job": JobRead.model_validate(job).model_dump(mode="json"),
            "note": "Encolado en ARQ. Al terminar, el clip queda en 'review' (aprobación humana).",
        }


def _audit_failure(
    db: Session, action: str, exc: AppError, entity_type: str, entity_id: uuid.UUID | None
) -> None:
    """Auditoría de una operación MCP rechazada (409 por derechos/plataforma, 422, 503...)."""
    blocked = isinstance(exc, ConflictError)
    _audit(
        db,
        LogLevel.WARNING,
        f"mcp.{action}_{'blocked' if blocked else 'failed'}",
        f"Operación {action} rechazada desde MCP: {exc.message}",
        entity_type,
        entity_id,
        {"status_code": exc.status_code},
    )


def main() -> None:
    configure_logging(stream=sys.stderr)  # stdout es del protocolo JSON-RPC
    logger.info("clip-factory MCP server starting transport=stdio")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
