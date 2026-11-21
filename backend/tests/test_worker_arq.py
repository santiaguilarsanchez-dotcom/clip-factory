"""Worker ARQ, ArqJobDispatcher (Redis real), handlers y configuración del dispatcher."""

import asyncio
import uuid
from contextlib import nullcontext

import pytest
import redis
from arq.connections import RedisSettings
from fastapi import BackgroundTasks
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services import job_dispatcher as dispatcher_module
from app.services import job_service
from app.services.errors import ServiceUnavailableError
from app.services.job_dispatcher import (
    DEMO_TASK,
    ArqJobDispatcher,
    BackgroundTaskJobDispatcher,
    arq_job_id,
    get_job_dispatcher,
)
from app.services.job_runner import NOT_IMPLEMENTED_MESSAGE
from app.worker import (
    WorkerSettings,
    run_clip_render_job,
    run_demo_simulation,
    run_transcribe_job,
)

from .test_api import API, make_job, make_rights, make_source, set_status

QUEUE_KEY = "arq:queue"


@pytest.fixture
def ctx(db_session):
    """Contexto del worker de prueba: misma sesión transaccional y sin esperas."""
    return {"session_factory": lambda: nullcontext(db_session), "step_delay": 0}


def valid_job(client, **over):
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    return make_job(client, source_id=source["id"], **over)


def events(client, job_id, **params):
    response = client.get(f"{API}/logs", params={"entity_id": job_id, "limit": 200, **params})
    assert response.status_code == 200
    return [log["event"] for log in response.json()]


def get(client, job_id):
    return client.get(f"{API}/jobs/{job_id}").json()


# --- handler de simulación -----------------------------------------------------------------
def test_demo_simulation_updates_progress_state_and_logs(client, ctx, monkeypatch):
    job = valid_job(client)
    seen: list[int] = []
    original = job_service.set_progress

    def spy(db, job_id, progress):
        seen.append(progress)
        return original(db, job_id, progress)

    monkeypatch.setattr(job_service, "set_progress", spy)
    asyncio.run(run_demo_simulation(ctx, job["id"]))

    done = get(client, job["id"])
    assert done["status"] == "candidate" and done["progress"] == 100
    assert done["started_at"] and done["completed_at"] and done["error_message"] is None
    assert seen == [25, 60]
    names = events(client, job["id"])
    assert {"job.run_started", "job.run_completed", "job.status_changed"} <= set(names)


def test_demo_simulation_continues_a_job_already_analyzing(client, ctx):
    job = valid_job(client)
    assert set_status(client, job["id"], "analyzing", progress=10).status_code == 200
    asyncio.run(run_demo_simulation(ctx, job["id"]))
    assert get(client, job["id"])["status"] == "candidate"


def test_demo_simulation_respects_rights_guard_and_marks_error(client, ctx):
    source = make_source(client)  # sin Rights
    job = make_job(client, source_id=source["id"])
    asyncio.run(run_demo_simulation(ctx, job["id"]))  # no lanza

    failed = get(client, job["id"])
    assert failed["status"] == "error"
    assert "derechos" in failed["error_message"]
    names = events(client, job["id"])
    assert "job.rights_blocked" in names and "job.run_failed" in names


def test_demo_simulation_skips_missing_or_finished_jobs(client, ctx):
    missing = str(uuid.uuid4())
    asyncio.run(run_demo_simulation(ctx, missing))
    assert events(client, missing, level="warning") == ["job.run_skipped"]

    job = valid_job(client)
    assert set_status(client, job["id"], "rejected").status_code == 200
    asyncio.run(run_demo_simulation(ctx, job["id"]))
    assert get(client, job["id"])["status"] == "rejected"
    assert "job.run_skipped" in events(client, job["id"], level="warning")


# --- stubs --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("handler", "name"),
    [(run_transcribe_job, "run_transcribe_job"), (run_clip_render_job, "run_clip_render_job")],
)
def test_future_handlers_fail_in_a_controlled_way(client, ctx, handler, name):
    job = make_job(client)
    asyncio.run(handler(ctx, job["id"]))
    stored = get(client, job["id"])
    assert stored["status"] == "error"
    assert stored["error_message"] == NOT_IMPLEMENTED_MESSAGE
    assert "Stage 2.3/2.4" in stored["error_message"]
    logs = client.get(f"{API}/logs", params={"entity_id": job["id"], "level": "warning"}).json()
    assert [log["event"] for log in logs] == ["job.handler_not_implemented"]
    assert logs[0]["metadata_json"] == {"handler": name}


def test_future_handler_leaves_terminal_jobs_untouched(client, ctx):
    job = make_job(client)
    assert set_status(client, job["id"], "rejected").status_code == 200
    asyncio.run(run_transcribe_job(ctx, job["id"]))
    assert get(client, job["id"])["status"] == "rejected"
    assert "job.handler_not_implemented" in events(client, job["id"], level="warning")


def test_future_handler_ignores_unknown_job(client, ctx):
    asyncio.run(run_clip_render_job(ctx, str(uuid.uuid4())))  # no lanza


# --- configuración del worker --------------------------------------------------------------
def test_worker_settings():
    assert WorkerSettings.max_jobs == 2
    assert WorkerSettings.job_timeout == 1800
    assert WorkerSettings.max_tries == 2
    assert WorkerSettings.keep_result == 0
    assert {f.__name__ for f in WorkerSettings.functions} == {
        "run_demo_simulation",
        "run_transcribe_job",
        "run_clip_render_job",
    }
    assert WorkerSettings.redis_settings.host == "127.0.0.1"
    assert WorkerSettings.redis_settings.port == get_settings().redis_port


# --- ArqJobDispatcher contra Redis real ------------------------------------------------------
@pytest.fixture
def raw_redis():
    settings = get_settings()
    connection = redis.Redis(host=settings.redis_host, port=settings.redis_port)
    yield connection
    connection.close()


def test_arq_dispatcher_enqueues_in_redis_and_is_idempotent(raw_redis):
    job_id = uuid.uuid4()
    key = arq_job_id(job_id)
    assert key == f"clip-factory:{job_id}"
    dispatcher = ArqJobDispatcher()
    try:
        dispatcher.dispatch(job_id, BackgroundTasks())
        assert raw_redis.exists(f"arq:job:{key}") == 1
        assert raw_redis.zscore(QUEUE_KEY, key) is not None
        # el mismo trabajo no se duplica ni falla al re-encolar
        dispatcher.dispatch(job_id, BackgroundTasks())
        assert asyncio.run(dispatcher._enqueue(job_id, DEMO_TASK)) is False
        members = [m.decode() for m in raw_redis.zrange(QUEUE_KEY, 0, -1)]
        assert members.count(key) == 1
    finally:
        raw_redis.zrem(QUEUE_KEY, key)
        raw_redis.delete(f"arq:job:{key}")
    assert raw_redis.zscore(QUEUE_KEY, key) is None


def test_arq_dispatcher_returns_503_logs_error_and_unblocks_job(client, db_session):
    unreachable = RedisSettings(host="127.0.0.1", port=1, conn_retries=0, conn_timeout=1)
    failing = ArqJobDispatcher(
        redis_settings=unreachable, session_factory=lambda: nullcontext(db_session)
    )
    client.app.dependency_overrides[get_job_dispatcher] = lambda: failing
    job = valid_job(client)

    response = client.post(f"{API}/jobs/{job['id']}/simulate")
    assert response.status_code == 503
    assert "Redis" in response.json()["detail"]
    stored = get(client, job["id"])
    assert stored["status"] == "error" and "Redis" in stored["error_message"]
    error_logs = client.get(f"{API}/logs", params={"entity_id": job["id"], "level": "error"}).json()
    assert "job.enqueue_failed" in {log["event"] for log in error_logs}
    assert "password" not in str(error_logs).lower()

    # tras reintentar (error -> received) el trabajo vuelve a poder simularse
    assert set_status(client, job["id"], "received").status_code == 200


def test_simulate_checks_rights_before_enqueueing(client):
    class Spy(ArqJobDispatcher):
        called = False

        def dispatch(self, *args, **kwargs):  # pragma: no cover - no debe llamarse
            Spy.called = True

    client.app.dependency_overrides[get_job_dispatcher] = lambda: Spy()
    source = make_source(client)  # sin Rights
    job = make_job(client, source_id=source["id"])
    assert client.post(f"{API}/jobs/{job['id']}/simulate").status_code == 409
    assert Spy.called is False


# --- selección del dispatcher y configuración -------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "expected"), [("arq", ArqJobDispatcher), ("background", BackgroundTaskJobDispatcher)]
)
def test_dispatcher_factory_follows_mode(monkeypatch, mode, expected):
    real = get_settings()
    monkeypatch.setattr(
        dispatcher_module,
        "get_settings",
        lambda: real.model_copy(update={"job_dispatcher_mode": mode}),
    )
    assert isinstance(get_job_dispatcher(), expected)


def test_background_dispatcher_only_supports_demo_task():
    with pytest.raises(ServiceUnavailableError):
        BackgroundTaskJobDispatcher().dispatch(
            uuid.uuid4(), BackgroundTasks(), "run_transcribe_job"
        )


def test_settings_validate_dispatcher_mode_and_local_redis():
    assert get_settings().job_dispatcher_mode in {"arq", "background"}
    with pytest.raises(ValidationError):
        Settings(job_dispatcher_mode="celery")
    with pytest.raises(ValidationError):
        Settings(redis_host="10.0.0.5")
    arq_settings = Settings(job_dispatcher_mode="background").arq_redis_settings(conn_retries=2)
    assert arq_settings.host == "127.0.0.1" and arq_settings.conn_retries == 2


def test_health_and_settings_expose_dispatcher_mode(client):
    mode = get_settings().job_dispatcher_mode
    health = client.get(f"{API}/health").json()
    assert health["job_dispatcher_mode"] == mode
    assert health["status"] == "ok" and set(health["checks"]) == {"database", "redis", "storage"}
    public = client.get(f"{API}/settings")
    assert public.json()["job_dispatcher_mode"] == mode
    assert get_settings().postgres_password.get_secret_value().lower() not in public.text.lower()
