"""Audio extraction (ffmpeg), transcription (faster-whisper) and /sources/{id}/transcribe.

Everything is deterministic and fast: ffmpeg/ffprobe are simulated with a fake `subprocess.run` and
faster-whisper with fake models; no model is downloaded.
"""

import asyncio
import json
import os
import subprocess
import uuid
import wave
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from arq.connections import RedisSettings
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services import media_service, transcription_service
from app.services.errors import ServiceUnavailableError
from app.services.job_dispatcher import (
    ArqJobDispatcher,
    JobDispatcher,
    get_job_dispatcher,
)
from app.services.storage import StorageError
from app.worker import run_transcribe_job

from .test_api import API, make_channel, make_job, make_rights, make_source, uid, warning_logs

RESULT = {
    "language": "es",
    "duration_seconds": 3.0,
    "full_text": "hello world",
    "segments": [
        {"start": 0.0, "end": 1.5, "text": "hello"},
        {"start": 1.5, "end": 3.0, "text": "world"},
    ],
    "model_name": "tiny-test",
    "device_used": "cuda",
    "compute_type_used": "float16",
}


@pytest.fixture
def media_file():
    """Create real test files inside storage/incoming and delete them at the end."""
    created: list[Path] = []
    folder = get_settings().storage_root / "incoming"

    def make() -> str:
        path = folder / f"tmp_test_{uid()}.wav"
        path.write_bytes(uuid.uuid4().bytes)  # unique content: no SHA-256 duplicates
        created.append(path)
        return f"incoming/{path.name}"

    yield make
    for path in created:
        path.unlink(missing_ok=True)


@pytest.fixture
def pipeline(monkeypatch):
    """Replace ffmpeg and faster-whisper; record calls and the state of the temporary WAV."""
    state = SimpleNamespace(
        extract_calls=[],
        transcribe_calls=[],
        wav_existed=None,
        result=dict(RESULT),
        extract_error=None,
        transcribe_error=None,
    )

    def fake_extract(source_path, output_wav_path):
        if state.extract_error:
            raise state.extract_error
        state.extract_calls.append((Path(source_path), Path(output_wav_path)))
        Path(output_wav_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_wav_path).write_bytes(b"RIFFfake")
        return Path(output_wav_path)

    def fake_transcribe(wav_path, model_name, device, compute_type, language=None):
        state.transcribe_calls.append((model_name, device, compute_type, language))
        state.wav_existed = Path(wav_path).is_file()
        if state.transcribe_error:
            raise state.transcribe_error
        return {**state.result, "model_name": model_name}

    monkeypatch.setattr(media_service, "extract_audio_wav", fake_extract)
    monkeypatch.setattr(transcription_service, "transcribe_audio", fake_transcribe)
    return state


def source_with_file(client, media_file, rights=None, **over):
    rights = rights or make_rights(client, allowed_platforms=[])
    return make_source(
        client, rights["id"], source_type="local_file", file_path=media_file(), **over
    )


def transcribe(client, source_id, **body):
    return client.post(f"{API}/sources/{source_id}/transcribe", json=body or None)


def get_job(client, job_id):
    return client.get(f"{API}/jobs/{job_id}").json()


def wav_for(job_id) -> Path:
    return get_settings().storage_root / "processing" / f"{job_id}.wav"


# --- synchronous validation (422 / 404) ---------------------------------------------------------
def test_transcribe_requires_file_path(client):
    source = make_source(client, make_rights(client)["id"])
    response = transcribe(client, source["id"])
    assert response.status_code == 422
    assert "file_path" in response.json()["detail"]


def test_transcribe_requires_file_on_disk(client):
    rights = make_rights(client)
    source = make_source(
        client, rights["id"], source_type="local_file", file_path=f"incoming/no_existe_{uid()}.wav"
    )
    response = transcribe(client, source["id"])
    assert response.status_code == 422
    assert "does not exist" in response.json()["detail"]
    assert client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []


def test_transcribe_unknown_source_channel_and_bad_body(client, media_file):
    assert transcribe(client, str(uuid.uuid4())).status_code == 404
    source = source_with_file(client, media_file)
    assert transcribe(client, source["id"], channel_id=str(uuid.uuid4())).status_code == 404
    assert transcribe(client, source["id"], priority=99).status_code == 422
    assert transcribe(client, source["id"], extra="x").status_code == 422
    assert client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []


# --- hard rights guard (409) ---------------------------------------------------------
@pytest.mark.parametrize(
    "rights_over",
    [
        {"verification_status": "expired"},
        {"verification_status": "pending"},
        {"verification_status": "revoked"},
        {"valid_from": "2020-01-01T00:00:00+00:00", "valid_until": "2021-01-01T00:00:00+00:00"},
    ],
)
def test_transcribe_blocked_by_invalid_rights(client, media_file, pipeline, rights_over):
    source = source_with_file(client, media_file, make_rights(client, **rights_over))
    response = transcribe(client, source["id"])
    assert response.status_code == 409
    assert "rights" in response.json()["detail"]
    assert client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []
    assert [w["event"] for w in warning_logs(client, source["id"])] == ["transcribe.rights_blocked"]
    assert pipeline.extract_calls == [] and pipeline.transcribe_calls == []


def test_transcribe_blocked_without_rights(client, media_file, pipeline):
    source = make_source(client, source_type="local_file", file_path=media_file())
    assert transcribe(client, source["id"]).status_code == 409
    assert [w["event"] for w in warning_logs(client, source["id"])] == ["transcribe.rights_blocked"]


def test_transcribe_blocked_when_channel_platform_not_allowed(client, media_file, pipeline):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["youtube_shorts"])
    source = source_with_file(client, media_file, rights)
    response = transcribe(client, source["id"], channel_id=channel["id"])
    assert response.status_code == 409
    assert "tiktok" in response.json()["detail"]
    assert [w["event"] for w in warning_logs(client, source["id"])] == [
        "transcribe.platform_blocked"
    ]
    assert client.get(f"{API}/jobs", params={"source_id": source["id"]}).json() == []


# --- flujo completo: endpoint + worker ----------------------------------------------------------
def test_transcribe_end_to_end_creates_transcript_and_cleans_wav(client, media_file, pipeline):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["tiktok"])
    source = source_with_file(client, media_file, rights)

    response = transcribe(client, source["id"], channel_id=channel["id"], language="es", priority=3)
    assert response.status_code == 202
    queued = response.json()
    assert queued["job_type"] == "transcribe" and queued["status"] == "analyzing"
    assert queued["progress"] == 10 and queued["priority"] == 3
    assert queued["channel_id"] == channel["id"] and queued["source_id"] == source["id"]

    job = get_job(client, queued["id"])  # the test dispatcher already ran the worker
    assert job["status"] == "candidate" and job["progress"] == 100
    assert job["completed_at"] and job["error_message"] is None

    transcripts = client.get(f"{API}/transcripts", params={"source_id": source["id"]}).json()
    assert len(transcripts) == 1
    transcript = transcripts[0]
    assert transcript["status"] == "completed" and transcript["job_id"] == queued["id"]
    assert transcript["full_text"] == "hello world" and transcript["language"] == "es"
    assert transcript["segments"] == RESULT["segments"]
    assert transcript["duration_seconds"] == 3.0
    assert transcript["model_name"] == get_settings().whisper_model

    assert job["output_payload"] == {
        "transcript_id": transcript["id"],
        "device_used": "cuda",
        "compute_type_used": "float16",
        "language": "es",
        "segments_count": 2,
        "duration_seconds": 3.0,
        "model_name": get_settings().whisper_model,
    }

    # the audio was extracted to storage/processing/{job_id}.wav and removed
    ((src, out),) = pipeline.extract_calls
    assert src.name == Path(source["file_path"]).name
    assert out == wav_for(queued["id"]) and pipeline.wav_existed is True
    assert not wav_for(queued["id"]).exists()
    settings = get_settings()
    assert pipeline.transcribe_calls == [
        (settings.whisper_model, settings.whisper_device, settings.whisper_compute_type, "es")
    ]

    logs = client.get(f"{API}/logs", params={"entity_id": queued["id"], "limit": 100}).json()
    events = {log["event"] for log in logs}
    assert {"job.created", "job.transcribe_queued", "transcribe.started"} <= events
    assert {"transcribe.completed", "job.status_changed"} <= events


def test_transcribe_without_channel_or_body_uses_defaults(client, media_file, pipeline):
    source = source_with_file(client, media_file)
    response = transcribe(client, source["id"])
    assert response.status_code == 202
    job = get_job(client, response.json()["id"])
    assert job["status"] == "candidate" and job["priority"] == 5 and job["channel_id"] is None
    assert pipeline.transcribe_calls[0][3] is None  # idioma autodetectado


def test_transcribe_failure_marks_error_and_still_removes_wav(client, media_file, pipeline):
    pipeline.transcribe_error = transcription_service.TranscriptionError("model unavailable")
    source = source_with_file(client, media_file)
    job_id = transcribe(client, source["id"]).json()["id"]

    job = get_job(client, job_id)
    assert job["status"] == "error" and job["error_message"] == "model unavailable"
    assert pipeline.wav_existed is True and not wav_for(job_id).exists()
    assert client.get(f"{API}/transcripts", params={"source_id": source["id"]}).json() == []
    error_logs = client.get(f"{API}/logs", params={"entity_id": job_id, "level": "error"}).json()
    assert "job.run_failed" in {log["event"] for log in error_logs}


def test_ffmpeg_missing_gives_clear_error(client, media_file, pipeline):
    pipeline.extract_error = media_service.MediaToolNotFoundError("ffmpeg is not installed")
    source = source_with_file(client, media_file)
    job = get_job(client, transcribe(client, source["id"]).json()["id"])
    assert job["status"] == "error" and "ffmpeg" in job["error_message"]
    assert pipeline.transcribe_calls == []


def test_unexpected_errors_do_not_leak_details(client, media_file, pipeline):
    pipeline.transcribe_error = RuntimeError(r"failure in C:\secret\path\model.bin")
    source = source_with_file(client, media_file)
    job = get_job(client, transcribe(client, source["id"]).json()["id"])
    assert job["status"] == "error" and "RuntimeError" in job["error_message"]
    assert "secreto" not in job["error_message"]


def test_silence_is_reported_as_error(client, media_file, pipeline):
    pipeline.result = {**RESULT, "full_text": "", "segments": []}
    source = source_with_file(client, media_file)
    job = get_job(client, transcribe(client, source["id"]).json()["id"])
    assert job["status"] == "error" and "speech" in job["error_message"]
    assert client.get(f"{API}/transcripts", params={"source_id": source["id"]}).json() == []


def test_worker_rechecks_rights_when_job_runs(client, db_session, media_file, pipeline):
    class Noop(JobDispatcher):
        def dispatch(self, job_id, background_tasks, task="run_demo_simulation"):
            pass

    client.app.dependency_overrides[get_job_dispatcher] = lambda: Noop()
    rights = make_rights(client)
    source = source_with_file(client, media_file, rights)
    job_id = transcribe(client, source["id"]).json()["id"]
    assert get_job(client, job_id)["status"] == "analyzing"

    client.patch(f"{API}/rights/{rights['id']}", json={"verification_status": "revoked"})
    ctx = {"session_factory": lambda: nullcontext(db_session)}
    asyncio.run(run_transcribe_job(ctx, job_id))

    job = get_job(client, job_id)
    assert job["status"] == "error" and "rights" in job["error_message"]
    assert pipeline.extract_calls == [] and not wav_for(job_id).exists()
    assert "job.rights_blocked" in {w["event"] for w in warning_logs(client, job_id)}


def test_worker_handler_runs_job_created_directly(client, db_session, media_file, pipeline):
    source = source_with_file(client, media_file)
    job = make_job(client, job_type="transcribe", source_id=source["id"], input_payload={})
    ctx = {"session_factory": lambda: nullcontext(db_session)}
    asyncio.run(run_transcribe_job(ctx, job["id"]))
    done = get_job(client, job["id"])
    assert done["status"] == "candidate" and done["output_payload"]["segments_count"] == 2


def test_worker_handler_skips_missing_job(client, db_session, pipeline):
    ctx = {"session_factory": lambda: nullcontext(db_session)}
    asyncio.run(run_transcribe_job(ctx, str(uuid.uuid4())))
    assert pipeline.extract_calls == []


def test_transcribe_returns_503_when_redis_is_down(client, db_session, media_file, pipeline):
    unreachable = RedisSettings(host="127.0.0.1", port=1, conn_retries=0, conn_timeout=1)
    failing = ArqJobDispatcher(
        redis_settings=unreachable, session_factory=lambda: nullcontext(db_session)
    )
    client.app.dependency_overrides[get_job_dispatcher] = lambda: failing
    source = source_with_file(client, media_file)
    response = transcribe(client, source["id"])
    assert response.status_code == 503 and "Redis" in response.json()["detail"]
    (job,) = client.get(f"{API}/jobs", params={"source_id": source["id"]}).json()
    assert job["status"] == "error" and "Redis" in job["error_message"]


# --- media_service (subprocess simulado) ---------------------------------------------------------
@pytest.fixture
def fake_subprocess(monkeypatch):
    calls = []
    behaviour = SimpleNamespace(returncode=0, stdout="", stderr="", writes_output=True)

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        if behaviour.writes_output and "-c:a" in args:
            Path(args[-1]).write_bytes(b"RIFFfake")
        return subprocess.CompletedProcess(
            args, behaviour.returncode, behaviour.stdout, behaviour.stderr
        )

    monkeypatch.setattr(media_service.subprocess, "run", fake_run)
    monkeypatch.setattr(media_service, "resolve_binary", lambda name: f"C:/bin/{name}.exe")
    return SimpleNamespace(calls=calls, behaviour=behaviour)


def test_extract_audio_wav_uses_argument_list_without_shell(fake_subprocess, media_file):
    source = get_settings().storage_root / media_file()
    out = get_settings().storage_root / "processing" / f"tmp_{uid()}.wav"
    try:
        result = media_service.extract_audio_wav(source, out)
        assert result == out.resolve() and out.is_file()
        ((args, kwargs),) = fake_subprocess.calls
        assert args == [
            "C:/bin/ffmpeg.exe",
            "-y",
            "-i",
            str(source.resolve()),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(out.resolve()),
        ]
        assert isinstance(args, list) and kwargs["shell"] is False
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["timeout"] > 0
    finally:
        out.unlink(missing_ok=True)


def test_extract_audio_wav_failure_is_sanitized_and_cleans_output(fake_subprocess, media_file):
    root = get_settings().storage_root
    source = root / media_file()
    out = root / "processing" / f"tmp_{uid()}.wav"
    fake_subprocess.behaviour.returncode = 1
    fake_subprocess.behaviour.stderr = f"Error opening {source}: Invalid data found"
    with pytest.raises(media_service.MediaProcessingError) as error:
        media_service.extract_audio_wav(source, out)
    assert "<storage>" in error.value.message and str(root) not in error.value.message
    assert not out.exists()


def test_extract_audio_wav_rejects_paths_outside_storage(fake_subprocess, tmp_path):
    outside = tmp_path / "x.wav"
    outside.write_bytes(b"x")
    inside = get_settings().storage_root / "processing" / "o.wav"
    with pytest.raises(StorageError):
        media_service.extract_audio_wav(outside, inside)
    with pytest.raises(StorageError):
        media_service.extract_audio_wav(inside, tmp_path / "out.wav")
    assert fake_subprocess.calls == []


def test_media_tools_missing_raise_503_error(monkeypatch, media_file):
    monkeypatch.setattr(media_service, "resolve_binary", lambda name: None)
    path = get_settings().storage_root / media_file()
    with pytest.raises(media_service.MediaToolNotFoundError) as error:
        media_service.probe_media(path)
    assert error.value.status_code == 503 and "FFPROBE_BIN" in error.value.message
    with pytest.raises(media_service.MediaToolNotFoundError):
        media_service.extract_audio_wav(path, get_settings().storage_root / "processing" / "z.wav")


def test_probe_media_parses_ffprobe_json(fake_subprocess, media_file):
    fake_subprocess.behaviour.stdout = json.dumps(
        {
            "format": {"duration": "3.052000", "format_name": "mov,mp4", "size": "12345"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "channels": 2,
                    "sample_rate": "48000",
                },
            ],
        }
    )
    info = media_service.probe_media(get_settings().storage_root / media_file())
    assert info["duration_seconds"] == 3.052 and info["size_bytes"] == 12345
    assert info["has_audio"] and info["has_video"]
    assert info["video"] == {"codec": "h264", "width": 1920, "height": 1080}
    assert info["audio"] == {"codec": "aac", "channels": 2, "sample_rate": 48000.0}
    ((args, kwargs),) = fake_subprocess.calls
    assert args[:2] == ["C:/bin/ffprobe.exe", "-v"] and "-show_streams" in args
    assert kwargs["shell"] is False


def test_probe_media_audio_only_and_invalid(fake_subprocess, media_file):
    path = get_settings().storage_root / media_file()
    fake_subprocess.behaviour.stdout = json.dumps(
        {"format": {"duration": "1.0"}, "streams": [{"codec_type": "audio", "codec_name": "pcm"}]}
    )
    info = media_service.probe_media(path)
    assert info["video"] is None and info["has_audio"] and not info["has_video"]
    fake_subprocess.behaviour.returncode = 1
    with pytest.raises(media_service.MediaProcessingError):
        media_service.probe_media(path)
    fake_subprocess.behaviour.returncode = 0
    fake_subprocess.behaviour.stdout = "not json"
    with pytest.raises(media_service.MediaProcessingError):
        media_service.probe_media(path)
    with pytest.raises(media_service.MediaProcessingError):
        media_service.probe_media(get_settings().storage_root / "incoming" / f"nada_{uid()}.mp4")


def test_tools_status_reports_availability_without_paths(monkeypatch):
    monkeypatch.setattr(media_service, "_tool_cache", {})
    monkeypatch.setattr(media_service, "resolve_binary", lambda name: None)
    status = media_service.tools_status(force=True)
    assert status == {
        "ffmpeg": {"available": False, "version": None},
        "ffprobe": {"available": False, "version": None},
    }


def test_no_shell_true_anywhere_in_media_code():
    source = Path(media_service.__file__).read_text(encoding="utf-8")
    assert "shell=True" not in source and "os.system" not in source


# --- transcription_service (modelos falsos) -----------------------------------------------------
class FakeModel:
    def __init__(self, label):
        self.label = label

    def transcribe(self, audio, language=None, beam_size=5):
        assert hasattr(audio, "dtype") and audio.dtype.name == "float32"  # array, not a path
        segments = [
            SimpleNamespace(start=0.12345, end=1.98765, text="  hello  "),
            SimpleNamespace(start=2.0, end=3.0, text=" world "),
        ]
        info = SimpleNamespace(language=language or "es", duration=3.0004)
        return iter(segments), info


def write_wav(path: Path, *, rate: int = 16000, channels: int = 1, samples: int = 1600) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x10" * samples * channels)
    return path


@pytest.fixture
def wav():
    """Valid WAV (16 kHz mono s16le) inside storage/processing; deleted at the end."""
    path = write_wav(get_settings().storage_root / "processing" / f"tmp_test_{uid()}.wav")
    yield path
    path.unlink(missing_ok=True)


@pytest.fixture
def loader(monkeypatch):
    calls = []
    behaviour = SimpleNamespace(fail_on=set())

    def fake_load(model_name, device, compute_type):
        calls.append((model_name, device, compute_type))
        if device in behaviour.fail_on:
            raise RuntimeError(f"{device} no disponible")
        return FakeModel(device)

    monkeypatch.setattr(transcription_service, "_load_model", fake_load)
    return SimpleNamespace(calls=calls, behaviour=behaviour)


def test_transcribe_audio_auto_prefers_cuda_float16(wav, loader):
    result = transcription_service.transcribe_audio(wav, "tiny", "auto", "auto")
    assert (result["device_used"], result["compute_type_used"]) == ("cuda", "float16")
    assert loader.calls == [("tiny", "cuda", "float16")]
    assert result["language"] == "es" and result["duration_seconds"] == 3.0
    assert result["segments"] == [
        {"start": 0.123, "end": 1.988, "text": "hello"},
        {"start": 2.0, "end": 3.0, "text": "world"},
    ]
    assert result["full_text"] == "hello world" and result["model_name"] == "tiny"


def test_transcribe_audio_auto_falls_back_to_cpu_int8(wav, loader):
    loader.behaviour.fail_on = {"cuda"}
    result = transcription_service.transcribe_audio(wav, "tiny", "auto", "auto", language="en")
    assert (result["device_used"], result["compute_type_used"]) == ("cpu", "int8")
    assert loader.calls == [("tiny", "cuda", "float16"), ("tiny", "cpu", "int8")]
    assert result["language"] == "en"


def test_transcribe_audio_auto_with_float16_request_uses_int8_on_cpu(wav, loader):
    loader.behaviour.fail_on = {"cuda"}
    result = transcription_service.transcribe_audio(wav, "tiny", "auto", "float16")
    assert loader.calls[-1] == ("tiny", "cpu", "int8") and result["compute_type_used"] == "int8"


def test_transcribe_audio_explicit_devices(wav, loader):
    assert (
        transcription_service.transcribe_audio(wav, "m", "cpu", "auto")["compute_type_used"]
        == "int8"
    )
    assert (
        transcription_service.transcribe_audio(wav, "m", "cuda", "int8_float16")[
            "compute_type_used"
        ]
        == "int8_float16"
    )
    loader.behaviour.fail_on = {"cuda"}
    with pytest.raises(transcription_service.TranscriptionError):
        transcription_service.transcribe_audio(
            wav, "m", "cuda", "auto"
        )  # no fallback if explicit


def test_transcribe_audio_both_devices_failing_raises_clear_error(wav, loader):
    loader.behaviour.fail_on = {"cuda", "cpu"}
    with pytest.raises(transcription_service.TranscriptionError) as error:
        transcription_service.transcribe_audio(wav, "m", "auto", "auto")
    assert "RuntimeError" in error.value.message and "unavailable" not in error.value.message


def test_transcribe_audio_rejects_missing_or_outside_files(loader, tmp_path):
    root = get_settings().storage_root
    with pytest.raises(transcription_service.TranscriptionError):
        transcription_service.transcribe_audio(root / "processing" / "nada.wav", "m", "cpu", "auto")
    with pytest.raises(StorageError):
        transcription_service.transcribe_audio(tmp_path / "x.wav", "m", "cpu", "auto")
    assert loader.calls == []


def test_find_cuda_dll_dirs_finds_installed_nvidia_wheels():
    if not transcription_service.cuda_runtime_installed():
        pytest.skip("nvidia-cublas/cudnn not installed")
    names = {path.parent.name for path in transcription_service.find_cuda_dll_dirs()}
    assert {"cublas", "cudnn"} <= names


def test_register_cuda_dll_dirs_adds_directories_once(monkeypatch):
    added = []
    folders = [Path("C:/venv/nvidia/cublas/bin"), Path("C:/venv/nvidia/cudnn/bin")]
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(
        os, "add_dll_directory", lambda p: added.append(p) or object(), raising=False
    )
    monkeypatch.setattr(transcription_service, "find_cuda_dll_dirs", lambda: folders)
    monkeypatch.setattr(
        transcription_service, "_dll_state", {"registered": False, "dirs": [], "handles": []}
    )
    monkeypatch.setenv("PATH", "C:/base")
    assert transcription_service.register_cuda_dll_dirs() == ["bin", "bin"]
    assert added == [str(f) for f in folders]
    assert os.environ["PATH"].startswith(str(folders[0])) and os.environ["PATH"].endswith("C:/base")
    transcription_service.register_cuda_dll_dirs()  # idempotente
    assert len(added) == 2


def test_register_cuda_dll_dirs_is_noop_outside_windows(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(
        transcription_service, "_dll_state", {"registered": False, "dirs": [], "handles": []}
    )
    assert transcription_service.register_cuda_dll_dirs() == []


def test_load_wav_samples_returns_normalized_float32(wav):
    samples = transcription_service.load_wav_samples(wav)
    assert samples.dtype.name == "float32" and len(samples) == 1600
    assert abs(float(samples[0]) - 0x1000 / 32768.0) < 1e-6 and float(abs(samples).max()) <= 1.0


def test_load_wav_samples_rejects_wrong_formats(tmp_path):
    for kwargs in ({"rate": 44100}, {"channels": 2}):
        bad = write_wav(tmp_path / "bad.wav", **kwargs)
        with pytest.raises(transcription_service.TranscriptionError):
            transcription_service.load_wav_samples(bad)
    not_wav = tmp_path / "x.wav"
    not_wav.write_bytes(b"this is not a wav")
    with pytest.raises(transcription_service.TranscriptionError):
        transcription_service.load_wav_samples(not_wav)


# --- configuration and public exposure ---------------------------------------------------
def test_whisper_and_ffmpeg_settings_validation():
    settings = get_settings()
    assert settings.whisper_device in {"auto", "cuda", "cpu"}
    assert settings.ffmpeg_bin and settings.ffprobe_bin
    with pytest.raises(ValidationError):
        Settings(whisper_device="tpu")
    with pytest.raises(ValidationError):
        Settings(whisper_compute_type="int4")
    with pytest.raises(ValidationError):
        Settings(whisper_model="")


def test_settings_endpoint_exposes_whisper_and_tools_without_paths(client, monkeypatch):
    monkeypatch.setattr(
        media_service,
        "tools_status",
        lambda force=False: {
            "ffmpeg": {"available": True, "version": "ffmpeg version 7.1"},
            "ffprobe": {"available": False, "version": None},
        },
    )
    response = client.get(f"{API}/settings")
    data = response.json()
    assert data["media_tools"]["ffmpeg"] == {"available": True, "version": "ffmpeg version 7.1"}
    assert data["media_tools"]["ffprobe"]["available"] is False
    settings = get_settings()
    assert data["whisper"]["model"] == settings.whisper_model
    assert data["whisper"]["device"] == settings.whisper_device
    assert isinstance(data["whisper"]["cuda_runtime_installed"], bool)
    assert data["integrations"]["ffmpeg"]["status"] == "available"
    assert data["integrations"]["whisper"]["status"] == "configured"
    text = response.text
    assert str(settings.storage_root) not in text and "FFMPEG_BIN" not in text
    assert settings.postgres_password.get_secret_value() not in text


def test_health_reports_tools_without_changing_status_contract(client, monkeypatch):
    monkeypatch.setattr(
        media_service,
        "tools_status",
        lambda force=False: {
            "ffmpeg": {"available": False, "version": None},
            "ffprobe": {"available": False, "version": None},
        },
    )
    health = client.get(f"{API}/health").json()
    assert set(health["checks"]) == {"database", "redis", "storage"}
    assert health["status"] == "ok"  # a missing ffmpeg does not degrade the status
    assert health["tools"]["ffmpeg"]["available"] is False


def test_background_dispatcher_supports_transcribe_task():
    from fastapi import BackgroundTasks

    from app.services.job_dispatcher import BackgroundTaskJobDispatcher

    tasks = BackgroundTasks()
    BackgroundTaskJobDispatcher().dispatch(uuid.uuid4(), tasks, "run_transcribe_job")
    assert len(tasks.tasks) == 1
    with pytest.raises(ServiceUnavailableError):
        BackgroundTaskJobDispatcher().dispatch(uuid.uuid4(), tasks, "other_task")


def test_cuda_runtime_installed_false_when_nvidia_package_missing(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError("No module named 'nvidia'")

    monkeypatch.setattr(transcription_service.importlib.util, "find_spec", missing)
    assert transcription_service.cuda_runtime_installed() is False
