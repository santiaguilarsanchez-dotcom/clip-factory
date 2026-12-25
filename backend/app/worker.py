"""ARQ worker for CLIP FACTORY.

Start it from `backend/` with the virtualenv active (Linux, macOS and Windows):

    arq app.worker.WorkerSettings

Handlers use synchronous SQLAlchemy: they run in a thread (`asyncio.to_thread`) so they do not
block the event loop. Each execution opens its own PostgreSQL session.
"""

import asyncio
import logging
import sys
import uuid
from typing import Any

from arq import cron
from arq.constants import default_queue_name

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.services import job_runner, job_service
from app.services.job_dispatcher import ARQ_JOB_ID_PREFIX

logger = logging.getLogger(__name__)

# ARQ writes Unicode arrows in its logs; with redirected output (cp1252 on Windows) that caused
# "Logging error". Replacing characters that cannot be encoded avoids the noise.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")

DEMO_STEP_DELAY = 0.5  # seconds between simulation steps


def _session_factory(ctx: dict[str, Any]):
    return ctx.get("session_factory", SessionLocal)


async def run_demo_simulation(ctx: dict[str, Any], job_id: str) -> None:
    """Safe simulation: progress 25 -> 60 -> 100 and status `candidate`."""
    await asyncio.to_thread(
        job_runner.execute_demo_simulation,
        _session_factory(ctx),
        uuid.UUID(job_id),
        ctx.get("step_delay", DEMO_STEP_DELAY),
    )


async def run_transcribe_job(ctx: dict[str, Any], job_id: str) -> None:
    """Extract audio with ffmpeg, transcribe with faster-whisper and store the Transcript."""
    await asyncio.to_thread(job_runner.execute_transcribe, _session_factory(ctx), uuid.UUID(job_id))


async def run_clip_render_job(ctx: dict[str, Any], job_id: str) -> None:
    """Render a 9:16 clip with FFmpeg (NVENC or x264) and leave it in `review`."""
    await asyncio.to_thread(
        job_runner.execute_clip_render, _session_factory(ctx), uuid.UUID(job_id)
    )


def _recover(session_factory, queued: set[uuid.UUID]) -> list[uuid.UUID]:
    with session_factory() as db:
        return job_service.recover_stale_jobs(
            db, get_settings().stale_job_timeout_seconds, skip_ids=queued
        )


async def sweep_stale_jobs(ctx: dict[str, Any]) -> None:
    """Recover orphaned jobs. A failed sweep is only logged: the next one tries again."""
    try:
        # ARQ keeps a job in the queue while it waits, runs or has a retry pending.
        members = await ctx["redis"].zrange(default_queue_name, 0, -1)
        queued = {
            uuid.UUID(member.decode().removeprefix(ARQ_JOB_ID_PREFIX))
            for member in members
            if member.decode().startswith(ARQ_JOB_ID_PREFIX)
        }
        recovered = await asyncio.to_thread(_recover, _session_factory(ctx), queued)
        if recovered:
            logger.warning("recovered stale jobs count=%s", len(recovered))
    except Exception as exc:  # noqa: BLE001
        logger.warning("stale job sweep failed error_type=%s", type(exc).__name__)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    logger.info("arq worker started max_jobs=%s", WorkerSettings.max_jobs)
    await sweep_stale_jobs(ctx)


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("arq worker stopped")


class WorkerSettings:
    functions = [run_demo_simulation, run_transcribe_job, run_clip_render_job]
    on_startup = startup
    on_shutdown = shutdown
    cron_jobs = [cron(sweep_stale_jobs, minute=set(range(0, 60, 5)))]  # every 5 minutes
    redis_settings = get_settings().arq_redis_settings()  # 127.0.0.1 only (validated in Settings)
    max_jobs = 2  # sized for local video/GPU workloads without exhausting VRAM
    job_timeout = 1800  # 30 minutes
    max_tries = 2
    # Do not keep results: with a stored result ARQ would refuse to re-enqueue the same
    # `_job_id` (e.g. retrying a job in error) during the following hour.
    keep_result = 0
