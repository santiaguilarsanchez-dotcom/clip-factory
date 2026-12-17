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

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.services import job_runner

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


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    logger.info("arq worker started max_jobs=%s", WorkerSettings.max_jobs)


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("arq worker stopped")


class WorkerSettings:
    functions = [run_demo_simulation, run_transcribe_job, run_clip_render_job]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = get_settings().arq_redis_settings()  # 127.0.0.1 only (validated in Settings)
    max_jobs = 2  # sized for local video/GPU workloads without exhausting VRAM
    job_timeout = 1800  # 30 minutes
    max_tries = 2
    # Do not keep results: with a stored result ARQ would refuse to re-enqueue the same
    # `_job_id` (e.g. retrying a job in error) during the following hour.
    keep_result = 0
