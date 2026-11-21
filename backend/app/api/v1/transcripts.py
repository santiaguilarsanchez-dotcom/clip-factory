import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, Limit, Offset
from app.schemas.transcript import TranscriptCreate, TranscriptRead
from app.services import transcript_service

router = APIRouter(prefix="/transcripts", tags=["transcripts"])


@router.post("", response_model=TranscriptRead, status_code=201)
def create_transcript(data: TranscriptCreate, db: DbSession):
    return transcript_service.create_transcript(db, data)


@router.get("", response_model=list[TranscriptRead])
def list_transcripts(
    db: DbSession,
    source_id: uuid.UUID | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    return transcript_service.list_transcripts(db, source_id, limit, offset)


@router.get("/{transcript_id}", response_model=TranscriptRead)
def get_transcript(transcript_id: uuid.UUID, db: DbSession):
    return transcript_service.get_transcript(db, transcript_id)
