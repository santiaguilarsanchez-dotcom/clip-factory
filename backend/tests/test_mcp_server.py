"""Servidor MCP local: herramientas registradas, límites de seguridad, auditoría y stdio."""

import asyncio
import json
import subprocess
import sys
import uuid
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from arq.connections import RedisSettings
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError

from app import mcp_server
from app.core.config import get_settings
from app.services.job_dispatcher import (
    ArqJobDispatcher,
    BackgroundTaskJobDispatcher,
    JobDispatcher,
)

from .test_api import API, make_channel, make_job, make_rights, make_source, uid

BACKEND_DIR = Path(__file__).resolve().parents[1]

EXPECTED_TOOLS = {
    # lectura
    "get_system_overview",
    "list_channels",
    "list_sources",
    "list_transcripts",
    "get_transcript",
    "list_clips",
    "list_jobs",
    "list_recent_logs",
    # escritura controlada
    "propose_clip_candidate",
    "enqueue_transcription",
    "enqueue_clip_render",
}
FORBIDDEN_WORDS = (
    "approve",
    "publish",
    "delete",
    "remove",
    "revoke",
    "rights",
    "write_file",
    "read_file",
    "sql",
    "exec",
    "shell",
    "upload",
    "download",
)
SEGMENTS = [
    {"start": 0.0, "end": 2.0, "text": "primera frase"},
    {"start": 2.0, "end": 5.0, "text": "segunda frase"},
]


class RecordingDispatcher(JobDispatcher):
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def dispatch(self, job_id, background_tasks, task="run_demo_simulation"):
        self.calls.append((str(job_id), task))


@pytest.fixture
def mcp_env(client, db_session, monkeypatch):
    """Las herramientas usan la sesión transaccional de prueba y un dispatcher que solo registra."""
    dispatcher = RecordingDispatcher()
    monkeypatch.setattr(mcp_server, "session_factory", lambda: nullcontext(db_session))
    monkeypatch.setattr(mcp_server, "_dispatcher", lambda: dispatcher)
    return SimpleNamespace(client=client, dispatcher=dispatcher)


@pytest.fixture
def media_file():
    created: list[Path] = []
    folder = get_settings().storage_root / "incoming"

    def make() -> str:
        path = folder / f"tmp_test_{uid()}.mp4"
        path.write_bytes(uuid.uuid4().bytes)
        created.append(path)
        return f"incoming/{path.name}"

    yield make
    for path in created:
        path.unlink(missing_ok=True)


def mcp_logs(client, **params):
    response = client.get(f"{API}/logs", params={"component": "mcp", "limit": 200, **params})
    assert response.status_code == 200
    return response.json()


def setup_clip(client, media_file, *, platform="tiktok", allowed=("tiktok",), **rights_over):
    channel = make_channel(client, platform=platform)
    rights = make_rights(client, allowed_platforms=list(allowed), **rights_over)
    source = make_source(client, rights["id"], source_type="local_file", file_path=media_file())
    transcript = client.post(
        f"{API}/transcripts",
        json={
            "source_id": source["id"],
            "model_name": "demo",
            "language": "es",
            "full_text": "primera frase segunda frase",
            "segments": SEGMENTS,
            "duration_seconds": 5.0,
        },
    ).json()
    clip = client.post(
        f"{API}/clips",
        json={
            "source_id": source["id"],
            "channel_id": channel["id"],
            "transcript_id": transcript["id"],
            "title": "clip",
            "start_sec": 0.0,
            "end_sec": 4.0,
        },
    ).json()
    return SimpleNamespace(
        channel=channel, rights=rights, source=source, transcript=transcript, clip=clip
    )


# --- herramientas registradas y límites duros de seguridad -------------------------------------
def test_registered_tools_are_exactly_the_approved_list():
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = [tool.name for tool in tools]
    assert len(names) == len(set(names))
    assert set(names) == EXPECTED_TOOLS


def test_no_tool_can_approve_publish_delete_or_manage_rights_or_files():
    names = [tool.name for tool in asyncio.run(mcp_server.mcp.list_tools())]
    for name in names:
        for word in FORBIDDEN_WORDS:
            assert word not in name.lower(), (name, word)
    # y ninguna herramienta acepta un estado de destino ni datos de Rights
    for tool in asyncio.run(mcp_server.mcp.list_tools()):
        properties = set((tool.input_schema or {}).get("properties", {}))
        assert "status" not in properties or tool.name.startswith("list_"), tool.name
        assert not properties & {"verification_status", "allowed_platforms", "evidence_ref", "path"}
    assert asyncio.run(mcp_server.mcp.list_resources()) == []
    assert asyncio.run(mcp_server.mcp.list_prompts()) == []


def test_write_tool_signatures_match_the_contract():
    schemas = {t.name: t.input_schema for t in asyncio.run(mcp_server.mcp.list_tools())}
    propose = schemas["propose_clip_candidate"]
    assert set(propose["properties"]) == {
        "source_id",
        "title",
        "start_sec",
        "end_sec",
        "channel_id",
        "transcript_id",
        "editorial_score",
        "editorial_reason",
    }
    assert set(propose["required"]) == {"source_id", "title", "start_sec", "end_sec"}
    assert set(schemas["enqueue_transcription"]["properties"]) == {
        "source_id",
        "channel_id",
        "language",
    }
    assert set(schemas["enqueue_clip_render"]["properties"]) == {"clip_id"}
    assert set(schemas["get_transcript"]["properties"]) == {"transcript_id"}
    assert set(schemas["list_recent_logs"]["properties"]) == {"limit", "level"}


def test_every_tool_has_a_description():
    for tool in asyncio.run(mcp_server.mcp.list_tools()):
        assert tool.description and len(tool.description) > 20, tool.name


# --- herramientas de lectura -------------------------------------------------------------------
def test_read_tools_return_data_without_secrets_or_system_paths(mcp_env, media_file):
    client = mcp_env.client
    setup = setup_clip(client, media_file)
    make_job(client, source_id=setup.source["id"])

    outputs = {
        "overview": mcp_server.get_system_overview(),
        "channels": mcp_server.list_channels(),
        "sources": mcp_server.list_sources(),
        "transcripts": mcp_server.list_transcripts(),
        "transcript": mcp_server.get_transcript(setup.transcript["id"]),
        "clips": mcp_server.list_clips(),
        "jobs": mcp_server.list_jobs(),
        "logs": mcp_server.list_recent_logs(limit=50),
    }
    dumped = json.dumps(outputs, ensure_ascii=False, default=str).lower()
    settings = get_settings()
    assert settings.postgres_password.get_secret_value().lower() not in dumped
    assert str(settings.storage_root).lower() not in dumped
    assert str(settings.storage_root).lower().replace(chr(92), "/") not in dumped
    assert "password" not in dumped and "c:" + chr(92) not in dumped

    # el archivo de la fuente solo aparece como ruta relativa
    mine = next(s for s in outputs["sources"] if s["id"] == setup.source["id"])
    assert mine["file_path"].startswith("incoming/")
    assert mine["effective_authorization"]["authorized"] is True


def test_system_overview_contents(mcp_env, media_file):
    setup_clip(mcp_env.client, media_file)
    data = mcp_server.get_system_overview()
    assert {"channels", "sources_by_status", "jobs_by_status", "recent_logs", "health"} <= set(data)
    assert set(data["clips_by_status"]) == {
        "candidate",
        "rendering",
        "review",
        "approved",
        "rejected",
        "error",
    }
    assert data["clips_by_status"]["candidate"] >= 1
    assert data["health"]["status"] in {"ok", "degraded"}
    assert set(data["pipeline"]) == {
        "job_dispatcher_mode",
        "ffmpeg_available",
        "whisper_model",
        "whisper_device",
        "video_encoder",
    }


def test_list_filters_and_transcript_tools(mcp_env, media_file):
    client = mcp_env.client
    setup = setup_clip(client, media_file)
    archived = make_channel(client)
    client.post(f"{API}/channels/{archived['id']}/archive")

    assert setup.channel["id"] in {c["id"] for c in mcp_server.list_channels(status="active")}
    assert archived["id"] in {c["id"] for c in mcp_server.list_channels(status="archived")}
    assert archived["id"] not in {c["id"] for c in mcp_server.list_channels(platform="tiktok")}
    only_tiktok = mcp_server.list_channels(platform="tiktok", status="active")
    assert all(c["platform"] == "tiktok" for c in only_tiktok)

    verified = {s["id"] for s in mcp_server.list_sources(status="registered")}
    assert setup.source["id"] in verified

    summaries = mcp_server.list_transcripts(source_id=setup.source["id"])
    assert [t["id"] for t in summaries] == [setup.transcript["id"]]
    assert summaries[0]["segments_count"] == 2 and "full_text" not in summaries[0]
    assert summaries[0]["text_preview"] == "primera frase segunda frase"
    full = mcp_server.get_transcript(setup.transcript["id"])
    assert full["full_text"] == "primera frase segunda frase" and full["segments"] == SEGMENTS

    clips = mcp_server.list_clips(
        status="candidate", source_id=setup.source["id"], channel_id=setup.channel["id"]
    )
    assert [c["id"] for c in clips] == [setup.clip["id"]]
    assert mcp_server.list_clips(status="approved", source_id=setup.source["id"]) == []

    job = make_job(client, source_id=setup.source["id"])
    assert job["id"] in {j["id"] for j in mcp_server.list_jobs(status="received")}
    assert mcp_server.list_jobs(status="published") == []


def test_list_recent_logs_limit_and_level(mcp_env):
    for _ in range(3):
        make_channel(mcp_env.client)
    assert len(mcp_server.list_recent_logs(limit=2)) == 2
    assert len(mcp_server.list_recent_logs(limit=0)) == 1  # mínimo 1
    assert len(mcp_server.list_recent_logs(limit=10_000)) <= 100  # máximo 100
    assert all(entry["level"] == "info" for entry in mcp_server.list_recent_logs(level="info"))
    assert mcp_server.list_recent_logs(limit=5, level="error") is not None


def test_read_tools_reject_bad_arguments_with_clear_errors(mcp_env):
    with pytest.raises(ToolError, match="status no válido"):
        mcp_server.list_channels(status="borrado")
    with pytest.raises(ToolError, match="platform no válido"):
        mcp_server.list_channels(platform="myspace")
    with pytest.raises(ToolError, match="UUID"):
        mcp_server.get_transcript("no-es-uuid")
    with pytest.raises(ToolError, match="no encontrada"):
        mcp_server.get_transcript(str(uuid.uuid4()))
    with pytest.raises(ToolError, match="level no válido"):
        mcp_server.list_recent_logs(level="ruidoso")
    with pytest.raises(ToolError, match="UUID"):
        mcp_server.list_clips(source_id="x")


# --- propose_clip_candidate --------------------------------------------------------------------
def test_propose_clip_candidate_creates_candidate_and_audits_as_mcp(mcp_env, media_file):
    setup = setup_clip(mcp_env.client, media_file)
    result = mcp_server.propose_clip_candidate(
        source_id=setup.source["id"],
        title="Momento clave",
        start_sec=0.5,
        end_sec=3.5,
        channel_id=setup.channel["id"],
        transcript_id=setup.transcript["id"],
        editorial_score=88.5,
        editorial_reason="Buen gancho al inicio",
    )
    assert result["status"] == "candidate"  # siempre candidato
    assert result["title"] == "Momento clave" and result["editorial_score"] == 88.5
    assert result["channel_id"] == setup.channel["id"]
    assert result["transcript_id"] == setup.transcript["id"]
    assert result["output_path"] is None and result["is_demo"] is False

    stored = mcp_env.client.get(f"{API}/clips/{result['id']}").json()
    assert stored["status"] == "candidate"
    logs = mcp_logs(mcp_env.client, entity_id=result["id"])
    assert [log["event"] for log in logs] == ["mcp.clip_proposed"]
    assert logs[0]["level"] == "info" and logs[0]["component"] == "mcp"
    assert logs[0]["metadata_json"]["via"] == "mcp"
    assert logs[0]["metadata_json"]["start_sec"] == 0.5


def test_propose_clip_candidate_works_without_optional_fields(mcp_env, media_file):
    source = make_source(mcp_env.client, source_type="local_file", file_path=media_file())
    result = mcp_server.propose_clip_candidate(source["id"], "Sin extras", 1, 6)
    assert result["status"] == "candidate" and result["channel_id"] is None


def test_propose_clip_candidate_validates_input(mcp_env, media_file):
    setup = setup_clip(mcp_env.client, media_file)
    other = make_source(mcp_env.client)
    foreign = mcp_env.client.post(
        f"{API}/transcripts",
        json={"source_id": other["id"], "model_name": "m", "full_text": "x", "segments": []},
    ).json()
    sid = setup.source["id"]
    bad_calls = [
        (dict(source_id=sid, title="t", start_sec=5, end_sec=5), "end_sec"),
        (dict(source_id=sid, title="t", start_sec=5, end_sec=1), "end_sec"),
        (dict(source_id=sid, title="t", start_sec=-1, end_sec=3), "start_sec"),
        (dict(source_id=sid, title="", start_sec=0, end_sec=3), "title"),
        (
            dict(source_id=sid, title="t", start_sec=0, end_sec=3, editorial_score=101),
            "editorial_score",
        ),
        (dict(source_id="no-uuid", title="t", start_sec=0, end_sec=3), "UUID"),
        (dict(source_id=str(uuid.uuid4()), title="t", start_sec=0, end_sec=3), "no encontrada"),
        (
            dict(source_id=sid, title="t", start_sec=0, end_sec=3, channel_id=str(uuid.uuid4())),
            "Canal",
        ),
        (
            dict(source_id=sid, title="t", start_sec=0, end_sec=3, transcript_id=str(uuid.uuid4())),
            "Transcripción",
        ),
        (
            dict(source_id=sid, title="t", start_sec=0, end_sec=3, transcript_id=foreign["id"]),
            "otra fuente",
        ),
        (
            dict(
                source_id=sid,
                title="t",
                start_sec=0,
                end_sec=9,
                transcript_id=setup.transcript["id"],
            ),
            "duración de la transcripción",
        ),
    ]
    for kwargs, expected in bad_calls:
        with pytest.raises(ToolError, match=expected):
            mcp_server.propose_clip_candidate(**kwargs)
    # solo existe el clip del setup: ninguna llamada inválida creó nada
    assert len(mcp_server.list_clips(source_id=sid)) == 1


# --- enqueue_transcription ---------------------------------------------------------------------
def test_enqueue_transcription_success_enqueues_and_audits(mcp_env, media_file):
    channel = make_channel(mcp_env.client, platform="tiktok")
    rights = make_rights(mcp_env.client, allowed_platforms=["tiktok"])
    source = make_source(
        mcp_env.client, rights["id"], source_type="local_file", file_path=media_file()
    )

    result = mcp_server.enqueue_transcription(source["id"], channel["id"], "es")
    job = result["job"]
    assert job["job_type"] == "transcribe" and job["status"] == "analyzing"
    assert job["channel_id"] == channel["id"] and job["input_payload"] == {"language": "es"}
    assert mcp_env.dispatcher.calls == [(job["id"], "run_transcribe_job")]
    events = [log["event"] for log in mcp_logs(mcp_env.client, entity_id=job["id"])]
    assert events == ["mcp.transcription_enqueued"]


@pytest.mark.parametrize(
    "rights_over",
    [
        {"verification_status": "expired"},
        {"verification_status": "pending"},
        {"verification_status": "revoked"},
        {"valid_from": "2020-01-01T00:00:00+00:00", "valid_until": "2021-01-01T00:00:00+00:00"},
    ],
)
def test_enqueue_transcription_blocked_by_invalid_rights(mcp_env, media_file, rights_over):
    rights = make_rights(mcp_env.client, **rights_over)
    source = make_source(
        mcp_env.client, rights["id"], source_type="local_file", file_path=media_file()
    )
    with pytest.raises(ToolError, match="derechos"):
        mcp_server.enqueue_transcription(source["id"])
    assert mcp_env.dispatcher.calls == []
    assert mcp_env.client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []
    blocked = mcp_logs(mcp_env.client, entity_id=source["id"], level="warning")
    assert [log["event"] for log in blocked] == ["mcp.transcription_blocked"]
    assert blocked[0]["component"] == "mcp"


def test_enqueue_transcription_blocked_without_rights_or_for_disallowed_platform(
    mcp_env, media_file
):
    bare = make_source(mcp_env.client, source_type="local_file", file_path=media_file())
    with pytest.raises(ToolError, match="Sin permiso"):
        mcp_server.enqueue_transcription(bare["id"])

    channel = make_channel(mcp_env.client, platform="tiktok")
    rights = make_rights(mcp_env.client, allowed_platforms=["youtube_shorts"])
    source = make_source(
        mcp_env.client, rights["id"], source_type="local_file", file_path=media_file()
    )
    with pytest.raises(ToolError, match="tiktok"):
        mcp_server.enqueue_transcription(source["id"], channel["id"])
    assert mcp_env.dispatcher.calls == []
    events = [w["event"] for w in mcp_logs(mcp_env.client, entity_id=source["id"], level="warning")]
    assert events == ["mcp.transcription_blocked"]


def test_enqueue_transcription_input_errors_are_audited_as_failures(mcp_env):
    rights = make_rights(mcp_env.client)
    no_file = make_source(mcp_env.client, rights["id"])
    with pytest.raises(ToolError, match="file_path"):
        mcp_server.enqueue_transcription(no_file["id"])
    missing = make_source(
        mcp_env.client,
        rights["id"],
        source_type="local_file",
        file_path=f"incoming/falta_{uid()}.mp4",
    )
    with pytest.raises(ToolError, match="no existe"):
        mcp_server.enqueue_transcription(missing["id"])
    with pytest.raises(ToolError, match="no encontrada"):
        mcp_server.enqueue_transcription(str(uuid.uuid4()))
    with pytest.raises(ToolError, match="UUID"):
        mcp_server.enqueue_transcription("x")
    failed = mcp_logs(mcp_env.client, entity_id=missing["id"], level="warning")
    assert [log["event"] for log in failed] == ["mcp.transcription_failed"]
    assert mcp_env.dispatcher.calls == []


# --- enqueue_clip_render -----------------------------------------------------------------------
def test_enqueue_clip_render_success_keeps_clip_out_of_approved(mcp_env, media_file):
    setup = setup_clip(mcp_env.client, media_file)
    result = mcp_server.enqueue_clip_render(setup.clip["id"])
    job = result["job"]
    assert job["job_type"] == "clip_render" and job["status"] == "editing"
    assert job["input_payload"] == {"clip_id": setup.clip["id"]}
    assert mcp_env.dispatcher.calls == [(job["id"], "run_clip_render_job")]
    clip = mcp_env.client.get(f"{API}/clips/{setup.clip['id']}").json()
    assert clip["status"] == "rendering" and clip["status"] not in {"approved", "published"}
    assert [log["event"] for log in mcp_logs(mcp_env.client, entity_id=job["id"])] == [
        "mcp.clip_render_enqueued"
    ]
    # un clip en 'rendering' no se vuelve a encolar
    with pytest.raises(ToolError, match="renderizando"):
        mcp_server.enqueue_clip_render(setup.clip["id"])
    assert len(mcp_env.dispatcher.calls) == 1


def test_enqueue_clip_render_blocked_by_rights_and_platform(mcp_env, media_file):
    expired = setup_clip(mcp_env.client, media_file, verification_status="expired")
    with pytest.raises(ToolError, match="derechos"):
        mcp_server.enqueue_clip_render(expired.clip["id"])
    assert [
        w["event"] for w in mcp_logs(mcp_env.client, entity_id=expired.clip["id"], level="warning")
    ] == ["mcp.clip_render_blocked"]

    wrong = setup_clip(mcp_env.client, media_file, platform="tiktok", allowed=("youtube_shorts",))
    with pytest.raises(ToolError, match="tiktok"):
        mcp_server.enqueue_clip_render(wrong.clip["id"])

    assert mcp_env.dispatcher.calls == []
    for setup in (expired, wrong):
        clip = mcp_env.client.get(f"{API}/clips/{setup.clip['id']}").json()
        assert clip["status"] == "candidate"
        assert (
            mcp_env.client.get(f"{API}/jobs", params={"source_id": setup.source["id"]}).json() == []
        )


def test_enqueue_clip_render_input_errors(mcp_env):
    with pytest.raises(ToolError, match="no encontrado"):
        mcp_server.enqueue_clip_render(str(uuid.uuid4()))
    with pytest.raises(ToolError, match="UUID"):
        mcp_server.enqueue_clip_render("x")
    source = make_source(mcp_env.client, make_rights(mcp_env.client)["id"])
    clip = mcp_env.client.post(
        f"{API}/clips", json={"source_id": source["id"], "title": "t", "start_sec": 0, "end_sec": 2}
    ).json()
    with pytest.raises(ToolError, match="file_path"):
        mcp_server.enqueue_clip_render(clip["id"])
    assert mcp_env.dispatcher.calls == []


# --- dispatcher ARQ obligatorio y Redis caído --------------------------------------------------
def test_mcp_requires_the_arq_dispatcher(client, db_session, monkeypatch, media_file):
    monkeypatch.setattr(mcp_server, "session_factory", lambda: nullcontext(db_session))
    monkeypatch.setattr(mcp_server, "get_job_dispatcher", lambda: BackgroundTaskJobDispatcher())
    source = make_source(
        client, make_rights(client)["id"], source_type="local_file", file_path=media_file()
    )
    with pytest.raises(ToolError, match="JOB_DISPATCHER_MODE=arq"):
        mcp_server.enqueue_transcription(source["id"])
    assert client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []

    monkeypatch.setattr(mcp_server, "get_job_dispatcher", lambda: ArqJobDispatcher())
    assert isinstance(mcp_server._dispatcher(), ArqJobDispatcher)


def test_redis_down_returns_clear_error_and_audits(client, db_session, monkeypatch, media_file):
    unreachable = RedisSettings(host="127.0.0.1", port=1, conn_retries=0, conn_timeout=1)
    failing = ArqJobDispatcher(
        redis_settings=unreachable, session_factory=lambda: nullcontext(db_session)
    )
    monkeypatch.setattr(mcp_server, "session_factory", lambda: nullcontext(db_session))
    monkeypatch.setattr(mcp_server, "_dispatcher", lambda: failing)
    source = make_source(
        client, make_rights(client)["id"], source_type="local_file", file_path=media_file()
    )
    with pytest.raises(ToolError, match="Redis"):
        mcp_server.enqueue_transcription(source["id"])
    (job,) = client.get(f"{API}/jobs", params={"source_id": source["id"]}).json()
    assert job["status"] == "error"
    assert "mcp.transcription_failed" in {
        log["event"] for log in mcp_logs(client, entity_id=source["id"], level="warning")
    }


# --- stdio: stdout solo para el protocolo ------------------------------------------------------
def test_stdio_server_writes_nothing_to_stdout_and_logs_to_stderr():
    # stdin cerrado: el servidor arranca, ve EOF y termina sin haber enviado nada por stdout
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        input=b"",
        capture_output=True,
        timeout=60,
        cwd=BACKEND_DIR,
        check=False,
    )
    assert result.stdout == b"", result.stdout[:200]
    assert b"MCP server starting" in result.stderr


def test_stdio_handshake_lists_the_exact_tools_and_calls_a_read_tool():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "app.mcp_server"], cwd=BACKEND_DIR
    )

    async def session():
        async with Client(params) as client:
            tools = await client.list_tools()
            result = await client.call_tool("list_recent_logs", {"limit": 3})
            denied = await client.call_tool("list_channels", {"status": "inexistente"})
            return tools, result, denied

    tools, result, denied = asyncio.run(asyncio.wait_for(session(), timeout=90))
    assert {t.name for t in tools.tools} == EXPECTED_TOOLS
    assert not result.is_error
    assert denied.is_error and "status no válido" in json.dumps(
        denied.model_dump(), default=str, ensure_ascii=False
    )
