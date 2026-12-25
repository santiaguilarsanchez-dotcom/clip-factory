"""Recovery of jobs left in analyzing/editing after a worker crash."""

import asyncio
import uuid
from contextlib import nullcontext
from datetime import timedelta

import pytest
from arq.constants import default_queue_name
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings
from app.models import (
    Clip,
    ClipStatus,
    JobStatus,
    JobType,
    LogLevel,
    ProcessingJob,
    Source,
    SourceType,
    SystemLog,
)
from app.services import job_service
from app.services.common import utcnow
from app.services.job_dispatcher import arq_job_id
from app.worker import WorkerSettings, startup, sweep_stale_jobs

TIMEOUT = 1800
OLD = timedelta(seconds=TIMEOUT + 60)


class FakeRedis:
    def __init__(self, *queued: uuid.UUID) -> None:
        self.members = [arq_job_id(job_id).encode() for job_id in queued]

    async def zrange(self, name, start, end):
        assert name == default_queue_name
        return self.members


def add_job(db, status, age=OLD, **over):
    job = ProcessingJob(
        job_type=over.pop("job_type", JobType.OTHER),
        status=status,
        updated_at=utcnow() - age,
        **over,
    )
    db.add(job)
    db.commit()
    return job


def recovery_logs(db, job_id):
    stmt = select(SystemLog).where(
        SystemLog.entity_id == job_id, SystemLog.event == "job.stale_recovered"
    )
    return list(db.scalars(stmt))


def recover(db, **kwargs):
    return job_service.recover_stale_jobs(db, timeout_seconds=TIMEOUT, **kwargs)


@pytest.mark.parametrize("status", [JobStatus.ANALYZING, JobStatus.EDITING])
def test_stale_active_job_is_moved_to_error_and_audited(db_session, status):
    job = add_job(db_session, status)
    assert job.id in recover(db_session)

    db_session.refresh(job)
    assert job.status == JobStatus.ERROR
    assert "retried" in job.error_message and job.completed_at is not None
    [log] = recovery_logs(db_session, job.id)
    assert log.level == LogLevel.WARNING and log.component == "worker"
    assert log.metadata_json["from_status"] == status.value


@pytest.mark.parametrize("status", [JobStatus.ANALYZING, JobStatus.EDITING])
def test_recent_active_job_is_untouched(db_session, status):
    job = add_job(db_session, status, age=timedelta(seconds=TIMEOUT - 60))
    assert job.id not in recover(db_session)
    db_session.refresh(job)
    assert job.status == status and job.error_message is None


@pytest.mark.parametrize(
    "status", [JobStatus.RECEIVED, JobStatus.REVIEW, JobStatus.APPROVED, JobStatus.ERROR]
)
def test_old_job_in_other_status_is_untouched(db_session, status):
    job = add_job(db_session, status, error_message="original")
    assert job.id not in recover(db_session)
    db_session.refresh(job)
    assert job.status == status and job.error_message == "original"
    assert recovery_logs(db_session, job.id) == []


def test_recovery_is_idempotent(db_session):
    job = add_job(db_session, JobStatus.ANALYZING)
    assert job.id in recover(db_session)
    assert recover(db_session) == []
    assert len(recovery_logs(db_session, job.id)) == 1


def test_job_still_held_by_the_queue_is_untouched(db_session):
    job = add_job(db_session, JobStatus.ANALYZING)
    assert job.id not in recover(db_session, skip_ids={job.id})
    db_session.refresh(job)
    assert job.status == JobStatus.ANALYZING


def test_stale_render_releases_its_clip(db_session):
    source = Source(source_type=SourceType.LOCAL_FILE, name="stale render", creator_name="test")
    db_session.add(source)
    db_session.flush()
    job = add_job(db_session, JobStatus.EDITING, job_type=JobType.CLIP_RENDER)
    clip = Clip(
        source_id=source.id,
        job_id=job.id,
        title="stuck",
        start_sec=0,
        end_sec=5,
        status=ClipStatus.RENDERING,
    )
    db_session.add(clip)
    db_session.commit()

    recover(db_session)
    db_session.refresh(clip)
    assert clip.status == ClipStatus.ERROR  # a renderable status, so it can be retried


@pytest.mark.parametrize("entrypoint", [startup, sweep_stale_jobs])
def test_worker_entrypoints_recover_only_unqueued_jobs(db_session, entrypoint):
    orphan = add_job(db_session, JobStatus.ANALYZING)
    queued = add_job(db_session, JobStatus.EDITING)
    ctx = {"session_factory": lambda: nullcontext(db_session), "redis": FakeRedis(queued.id)}

    asyncio.run(entrypoint(ctx))

    db_session.refresh(orphan)
    db_session.refresh(queued)
    assert orphan.status == JobStatus.ERROR
    assert queued.status == JobStatus.EDITING


def test_sweep_failure_does_not_crash_the_worker():
    asyncio.run(sweep_stale_jobs({}))  # no redis in ctx: logged, not raised


def test_worker_schedules_the_sweep():
    assert WorkerSettings.on_startup is startup
    [job] = WorkerSettings.cron_jobs
    assert job.coroutine is sweep_stale_jobs


def test_stale_job_timeout_must_be_positive():
    assert Settings.model_fields["stale_job_timeout_seconds"].default == TIMEOUT
    with pytest.raises(ValidationError):
        Settings(stale_job_timeout_seconds=0)
