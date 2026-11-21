"""Servicio de transcripciones: alta, consulta y auditoría."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LogLevel, ProcessingJob, Source, Transcript
from app.schemas.transcript import TranscriptCreate
from app.services.audit import record_log
from app.services.errors import NotFoundError

COMPONENT = "transcript_service"


def get_transcript(db: Session, transcript_id: uuid.UUID) -> Transcript:
    transcript = db.get(Transcript, transcript_id)
    if transcript is None:
        raise NotFoundError("Transcripción no encontrada")
    return transcript


def list_transcripts(
    db: Session,
    source_id: uuid.UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Transcript]:
    stmt = select(Transcript).order_by(Transcript.created_at.desc())
    if source_id is not None:
        stmt = stmt.where(Transcript.source_id == source_id)
    return list(db.scalars(stmt.limit(limit).offset(offset)))


def create_transcript(db: Session, data: TranscriptCreate) -> Transcript:
    if db.get(Source, data.source_id) is None:
        raise NotFoundError("Fuente no encontrada")
    if data.job_id is not None and db.get(ProcessingJob, data.job_id) is None:
        raise NotFoundError("Trabajo no encontrado")
    values = data.model_dump(mode="json")
    values["source_id"] = data.source_id
    values["job_id"] = data.job_id
    values["status"] = data.status
    transcript = Transcript(**values)
    db.add(transcript)
    db.flush()
    record_log(
        db,
        LogLevel.INFO,
        "transcript.created",
        COMPONENT,
        "Transcripción registrada",
        "transcript",
        transcript.id,
        {
            "source_id": str(data.source_id),
            "model_name": data.model_name,
            "segments": len(data.segments),
            "status": data.status.value,
        },
    )
    db.commit()
    db.refresh(transcript)
    return transcript
