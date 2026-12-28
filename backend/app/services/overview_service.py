"""General overview, logs and public settings (no secrets)."""

import uuid
from typing import get_args

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import SubtitleStylePreset, get_settings
from app.models import (
    Channel,
    ChannelStatus,
    JobStatus,
    LogLevel,
    ProcessingJob,
    Source,
    SourceStatus,
    SystemLog,
)
from app.schemas.overview import ChannelCounts, HealthSummary, OverviewResponse
from app.schemas.settings import AppSettingsPublic
from app.services import media_service, storage, transcription_service
from app.services.health_service import overall_status, run_health_checks


def _count_by(db: Session, column) -> dict[str, int]:
    rows = db.execute(select(column, func.count()).group_by(column)).all()
    return {(key.value if hasattr(key, "value") else str(key)): total for key, total in rows}


def get_overview(db: Session) -> OverviewResponse:
    channel_counts = _count_by(db, Channel.status)
    sources = _count_by(db, Source.status)
    jobs = _count_by(db, ProcessingJob.status)
    logs = list(db.scalars(select(SystemLog).order_by(SystemLog.created_at.desc()).limit(10)))
    checks = run_health_checks()
    return OverviewResponse(
        channels=ChannelCounts(
            total=sum(channel_counts.values()),
            active=channel_counts.get(ChannelStatus.ACTIVE.value, 0),
            paused=channel_counts.get(ChannelStatus.PAUSED.value, 0),
            archived=channel_counts.get(ChannelStatus.ARCHIVED.value, 0),
        ),
        sources_by_status={s.value: sources.get(s.value, 0) for s in SourceStatus},
        jobs_by_status={s.value: jobs.get(s.value, 0) for s in JobStatus},
        recent_logs=logs,  # type: ignore[arg-type]
        health=HealthSummary(
            status=overall_status(checks), checks={k: v["status"] for k, v in checks.items()}
        ),
    )


def list_logs(
    db: Session,
    level: LogLevel | None = None,
    component: str | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[SystemLog]:
    stmt = select(SystemLog).order_by(SystemLog.created_at.desc())
    if level is not None:
        stmt = stmt.where(SystemLog.level == level)
    if component:
        stmt = stmt.where(SystemLog.component == component)
    if entity_type:
        stmt = stmt.where(SystemLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(SystemLog.entity_id == entity_id)
    return list(db.scalars(stmt.limit(limit)))


def get_public_settings() -> AppSettingsPublic:
    s = get_settings()
    tools = media_service.tools_status()
    return AppSettingsPublic(
        app_name=s.app_name,
        app_env=s.app_env,
        version=__version__,
        api_host=s.api_host,
        api_port=s.api_port,
        cors_origins=s.cors_origins_list,
        job_dispatcher_mode=s.job_dispatcher_mode,
        database={"host": s.postgres_host, "port": s.postgres_port, "name": s.postgres_db},
        redis={"host": s.redis_host, "port": s.redis_port},
        media_tools=tools,
        video_encoder=s.ffmpeg_video_encoder,
        subtitle_format=s.subtitle_format,
        subtitle_style_preset=s.subtitle_style_preset,
        subtitle_style_presets=list(get_args(SubtitleStylePreset)),
        whisper={
            "model": s.whisper_model,
            "device": s.whisper_device,
            "compute_type": s.whisper_compute_type,
            "cuda_runtime_installed": transcription_service.cuda_runtime_installed(),
        },
        storage=storage.storage_summary(),
        integrations={
            "mcp": {
                "status": "available",
                "detail": (
                    "Local MCP server (stdio) with 11 tools: read-only queries plus audited "
                    "actions (propose clips, enqueue transcription and render). It cannot "
                    "approve, publish or manage rights."
                ),
            },
            "ffmpeg": {
                "status": "available" if tools["ffmpeg"]["available"] else "not_found",
                "detail": (
                    tools["ffmpeg"]["version"] or "FFmpeg available"
                    if tools["ffmpeg"]["available"]
                    else "FFmpeg is not installed or is not on the PATH (see docs/SETUP.md)"
                ),
            },
            "whisper": {
                "status": "configured",
                "detail": (
                    f"Local faster-whisper: model {s.whisper_model}, "
                    f"device {s.whisper_device}"
                ),
            },
            "n8n": {"status": "not_configured", "detail": "Planned for future versions"},
            "publishing": {
                "status": "disabled",
                "detail": "Real publishing is disabled by design: approval stays with a human",
            },
        },
    )
