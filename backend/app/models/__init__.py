"""Importar todos los modelos aquí para que Alembic los detecte en Base.metadata."""

from app.models.channel import Channel, ChannelPlatform, ChannelStatus
from app.models.clip import Clip, ClipStatus
from app.models.processing_job import JobStatus, JobType, ProcessingJob
from app.models.rights import Rights, VerificationStatus
from app.models.source import Source, SourceStatus, SourceType
from app.models.system_log import LogLevel, SystemLog
from app.models.transcript import Transcript, TranscriptStatus

__all__ = [
    "Channel",
    "ChannelPlatform",
    "ChannelStatus",
    "Clip",
    "ClipStatus",
    "JobStatus",
    "JobType",
    "LogLevel",
    "ProcessingJob",
    "Rights",
    "Source",
    "SourceStatus",
    "SourceType",
    "SystemLog",
    "Transcript",
    "TranscriptStatus",
    "VerificationStatus",
]
