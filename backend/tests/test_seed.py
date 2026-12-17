"""The demo seed is idempotent and leaves the database clean (runs in a transaction)."""

from sqlalchemy import delete, func, select

from app.models import Channel, Clip, ProcessingJob, Rights, Source, SystemLog, Transcript
from app.seed import seed_demo
from app.services.rights_service import is_rights_valid


def _counts(db):
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in (Channel, Rights, Source, ProcessingJob, SystemLog)
    }


def _clear_demo(db):
    """Remove demo rows already present in a developer database (rolled back with the test)."""
    for model in (Clip, Transcript, ProcessingJob, Source, Rights, Channel):
        db.execute(delete(model).where(model.is_demo))


def test_seed_is_idempotent(db_session):
    _clear_demo(db_session)
    seed_demo(db_session)
    after_first = _counts(db_session)
    second = seed_demo(db_session)
    assert second == {"channels": 0, "rights": 0, "sources": 0, "jobs": 0}
    assert _counts(db_session) == after_first

    demo = {
        "channels": db_session.scalars(select(Channel).where(Channel.is_demo)).all(),
        "rights": db_session.scalars(select(Rights).where(Rights.is_demo)).all(),
        "sources": db_session.scalars(select(Source).where(Source.is_demo)).all(),
        "jobs": db_session.scalars(select(ProcessingJob).where(ProcessingJob.is_demo)).all(),
    }
    assert len(demo["channels"]) == 3
    assert len(demo["rights"]) == 2
    assert len(demo["sources"]) == 3
    assert len(demo["jobs"]) == 3
    assert all(c.name.startswith("[DEMO]") for c in demo["channels"])
    assert all(s.name.startswith("[DEMO]") for s in demo["sources"])


def test_seed_covers_rights_scenarios(db_session):
    _clear_demo(db_session)
    seed_demo(db_session)
    sources = {s.name: s for s in db_session.scalars(select(Source).where(Source.is_demo))}
    valid = sources["[DEMO] Interview with valid rights"]
    expired = sources["[DEMO] Stream with expired rights"]
    bare = sources["[DEMO] Podcast with no rights assigned"]
    assert is_rights_valid(valid.rights)[0] is True
    assert is_rights_valid(expired.rights)[0] is False
    assert bare.rights is None
    statuses = {
        j.status.value
        for j in db_session.scalars(select(ProcessingJob).where(ProcessingJob.is_demo))
    }
    assert statuses == {"received", "review", "error"}
    error_job = db_session.scalar(
        select(ProcessingJob).where(ProcessingJob.status == "error", ProcessingJob.is_demo)
    )
    assert error_job.error_message and "[DEMO]" in error_job.error_message
