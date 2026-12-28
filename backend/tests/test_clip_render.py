"""Clip Engine: SRT, 9:16 render (simulated FFmpeg), render/media endpoints and worker."""

import asyncio
import subprocess
import uuid
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from arq.connections import RedisSettings
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.models import Clip
from app.services import clip_render_service, media_service
from app.services.clip_render_service import (
    build_ffmpeg_args,
    format_srt_timestamp,
    generate_clip_srt,
    render_clip_video,
)
from app.services.job_dispatcher import ArqJobDispatcher, JobDispatcher, get_job_dispatcher
from app.services.storage import StorageError
from app.worker import run_clip_render_job

from .test_api import API, make_channel, make_job, make_rights, make_source, uid, warning_logs

SEGMENTS = [
    {"start": 0.0, "end": 1.0, "text": "intro"},
    {"start": 1.0, "end": 3.0, "text": "hello world"},
    {"start": 3.5, "end": 6.0, "text": "end"},
]
EXPECTED_SRT = (
    "1\n00:00:00,000 --> 00:00:00,500\nintro\n\n"
    "2\n00:00:00,500 --> 00:00:02,500\nhello world\n\n"
    "3\n00:00:03,000 --> 00:00:03,500\nend\n"
)


@pytest.fixture(autouse=True)
def srt_mode(monkeypatch):
    """This module is the SRT backwards-compatibility suite; ASS lives in test_ass_subtitles."""
    monkeypatch.setattr(get_settings(), "subtitle_format", "srt")


# --- generate_clip_srt ---------------------------------------------------------------------
def test_srt_shifts_and_trims_timestamps_to_the_clip_window():
    assert generate_clip_srt(SEGMENTS, 0.5, 4.0) == EXPECTED_SRT


def test_srt_clips_segments_that_cross_the_window_edges():
    segments = [
        {"start": 0.0, "end": 2.0, "text": "a"},
        {"start": 2.0, "end": 5.0, "text": "b"},
        {"start": 5.0, "end": 9.0, "text": "c"},
        {"start": 20.0, "end": 25.0, "text": "d"},
    ]
    srt = generate_clip_srt(segments, 1.5, 6.0)
    assert srt == (
        "1\n00:00:00,000 --> 00:00:00,500\na\n\n"
        "2\n00:00:00,500 --> 00:00:03,500\nb\n\n"
        "3\n00:00:03,500 --> 00:00:04,500\nc\n"
    )


def test_srt_is_empty_without_overlapping_segments():
    assert generate_clip_srt([], 0, 5) == ""
    assert generate_clip_srt(None, 0, 5) == ""
    assert generate_clip_srt(SEGMENTS, 10, 20) == ""
    # edges that merely touch do not count as overlap
    assert generate_clip_srt([{"start": 0, "end": 5, "text": "x"}], 5, 8) == ""
    assert generate_clip_srt([{"start": 8, "end": 9, "text": "x"}], 5, 8) == ""


def test_srt_skips_blank_and_malformed_segments():
    segments = [
        {"start": 0, "end": 2, "text": "   "},
        {"start": "x", "end": 2, "text": "mal"},
        {"end": 2, "text": "no start"},
        {"start": 1, "end": 2, "text": "  ok  "},
    ]
    assert generate_clip_srt(segments, 0, 3) == "1\n00:00:01,000 --> 00:00:02,000\nok\n"


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "00:00:00,000"),
        (1.5, "00:00:01,500"),
        (3661.5, "01:01:01,500"),
        (0.9996, "00:00:01,000"),
    ],
)
def test_srt_timestamp_format(seconds, expected):
    assert format_srt_timestamp(seconds) == expected


# --- FFmpeg arguments ------------------------------------------------------------------
def args_for(**over):
    params = {
        "ffmpeg": "C:/bin/ffmpeg.exe",
        "source_rel": "incoming/v.mp4",
        "output_rel": "processing/j.mp4",
        "start_sec": 0.5,
        "end_sec": 4.0,
        "encoder": "h264_nvenc",
        "has_audio": True,
        "subtitle_rel": "completed/c.srt",
    }
    params.update(over)
    return build_ffmpeg_args(**params)


def test_ffmpeg_args_with_audio_subtitles_and_nvenc():
    args = args_for()
    assert isinstance(args, list) and args[0] == "C:/bin/ffmpeg.exe"
    assert args.index("-ss") < args.index("-i")  # fast seek before the input
    assert args[args.index("-ss") + 1] == "0.500" and args[args.index("-t") + 1] == "3.500"
    vf = args[args.index("-vf") + 1]
    assert vf.startswith("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
    assert ",subtitles='completed/c.srt':force_style='" in vf
    assert args[args.index("-af") + 1] == "loudnorm=I=-14:TP=-1.5:LRA=11"
    assert args[args.index("-c:v") + 1] == "h264_nvenc"
    assert args[args.index("-c:a") + 1] == "aac" and args[args.index("-b:a") + 1] == "192k"
    assert args[args.index("-ar") + 1] == "48000"
    assert args[args.index("-movflags") + 1] == "+faststart" and args[-1] == "processing/j.mp4"


def test_subtitle_style_uses_configured_font_and_size(monkeypatch):
    custom = get_settings().model_copy(
        update={"subtitle_font": "DejaVu Sans", "subtitle_font_size": 20}
    )
    monkeypatch.setattr(clip_render_service, "get_settings", lambda: custom)
    style = clip_render_service.subtitle_style()
    assert style.startswith("FontName=DejaVu Sans,FontSize=20,")
    vf = args_for()[args_for().index("-vf") + 1]
    assert "force_style='FontName=DejaVu Sans,FontSize=20," in vf


@pytest.mark.parametrize("font", ["Arial',x", "a:b", "a,b", "a\\b", "", "x" * 101])
def test_subtitle_font_rejects_filter_injection(font):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            postgres_db="x",
            postgres_user="x",
            postgres_password="x",
            subtitle_font=font,
        )


def test_ffmpeg_args_libx264_without_audio_or_subtitles():
    args = args_for(encoder="libx264", has_audio=False, subtitle_rel=None)
    assert "-an" in args and "-af" not in args and "-c:a" not in args
    assert "subtitles" not in args[args.index("-vf") + 1]
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-preset") + 1] == "fast" and args[args.index("-crf") + 1] == "20"


def test_ffmpeg_args_reject_unsafe_subtitle_paths_and_unknown_encoders():
    for bad in ("C:/x.srt", "a b.srt", "x';rm.srt", "..\\x.srt"):
        with pytest.raises(media_service.MediaProcessingError):
            args_for(subtitle_rel=bad)
    with pytest.raises(media_service.MediaProcessingError):
        args_for(encoder="hevc_nvenc")


# --- render_clip_video (subprocess simulado) -----------------------------------------------
@pytest.fixture
def cleanup():
    paths: list[Path] = []
    yield paths
    for path in paths:
        path.unlink(missing_ok=True)


@pytest.fixture
def media_file(cleanup):
    folder = get_settings().storage_root / "incoming"

    def make() -> str:
        path = folder / f"tmp_test_{uid()}.mp4"
        path.write_bytes(uuid.uuid4().bytes)
        cleanup.append(path)
        return f"incoming/{path.name}"

    return make


@pytest.fixture
def ffmpeg_sim(monkeypatch, cleanup):
    """Simulate ffmpeg/ffprobe: record the calls and write the temporary MP4."""
    root = get_settings().storage_root
    state = SimpleNamespace(
        calls=[],
        fail_encoders=set(),
        source_info={
            "duration_seconds": 5.0,
            "has_audio": True,
            "has_video": True,
        },
        output_duration=3.5,
    )

    def fake_run(args, **kwargs):
        state.calls.append((list(args), kwargs))
        encoder = args[args.index("-c:v") + 1]
        if encoder in state.fail_encoders:
            return subprocess.CompletedProcess(args, 1, "", f"Error: {encoder} unavailable")
        output = Path(kwargs["cwd"]) / args[-1]
        output.write_bytes(b"MP4FAKE")
        cleanup.append(output)
        return subprocess.CompletedProcess(args, 0, "", "")

    def fake_probe(path):
        if "processing" in Path(path).parts:
            return {"duration_seconds": state.output_duration, "has_audio": True, "has_video": True}
        return state.source_info

    monkeypatch.setattr(media_service.subprocess, "run", fake_run)
    monkeypatch.setattr(media_service, "resolve_binary", lambda name: f"C:/bin/{name}.exe")
    monkeypatch.setattr(media_service, "probe_media", fake_probe)
    state.root = root
    return state


def render(media_file, **over):
    clip_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
    params = {
        "clip_id": clip_id,
        "job_id": job_id,
        "source_file_path": media_file(),
        "start_sec": 0.5,
        "end_sec": 4.0,
        "subtitle_text": EXPECTED_SRT,
    }
    params.update(over)
    return params, render_clip_video(**params)


def test_render_uses_relative_paths_cwd_and_no_shell(ffmpeg_sim, media_file, cleanup):
    params, result = render(media_file, encoder="h264_nvenc")
    cid, jid = params["clip_id"], params["job_id"]
    ((args, kwargs),) = ffmpeg_sim.calls
    assert kwargs["shell"] is False and Path(kwargs["cwd"]) == ffmpeg_sim.root
    assert isinstance(args, list) and args[args.index("-i") + 1] == params["source_file_path"]
    vf = args[args.index("-vf") + 1]
    assert f"subtitles='completed/{cid}.srt'" in vf  # relative and with slashes: no C: or \\
    assert "C:" not in vf and chr(92) not in vf
    assert args[-1] == f"processing/{jid}.mp4" and "-an" not in args

    assert result["output_rel_path"] == f"completed/{cid}.mp4"
    assert result["subtitle_rel_path"] == f"completed/{cid}.srt"
    assert result["encoder_used"] == "h264_nvenc" and result["has_audio"] is True
    assert result["file_size_bytes"] == len(b"MP4FAKE") and result["duration_seconds"] == 3.5
    final = ffmpeg_sim.root / result["output_rel_path"]
    srt = ffmpeg_sim.root / result["subtitle_rel_path"]
    cleanup.extend([final, srt])
    assert final.is_file() and srt.read_text(encoding="utf-8") == EXPECTED_SRT
    assert not (ffmpeg_sim.root / f"processing/{jid}.mp4").exists()  # moved, not copied


def test_render_auto_falls_back_from_nvenc_to_libx264(ffmpeg_sim, media_file, cleanup):
    ffmpeg_sim.fail_encoders = {"h264_nvenc"}
    params, result = render(media_file, encoder="auto")
    cleanup.append(ffmpeg_sim.root / result["output_rel_path"])
    cleanup.append(ffmpeg_sim.root / result["subtitle_rel_path"])
    assert result["encoder_used"] == "libx264"
    encoders = [a[a.index("-c:v") + 1] for a, _ in ffmpeg_sim.calls]
    assert encoders == ["h264_nvenc", "libx264"]
    fallback_args = ffmpeg_sim.calls[1][0]
    assert fallback_args[fallback_args.index("-crf") + 1] == "20"
    assert fallback_args[fallback_args.index("-preset") + 1] == "fast"


def test_render_auto_uses_nvenc_first_and_explicit_encoders_do_not_fall_back(
    ffmpeg_sim, media_file, cleanup
):
    _, first = render(media_file, encoder="auto")
    cleanup.extend(
        [ffmpeg_sim.root / first["output_rel_path"], ffmpeg_sim.root / first["subtitle_rel_path"]]
    )
    assert first["encoder_used"] == "h264_nvenc" and len(ffmpeg_sim.calls) == 1

    ffmpeg_sim.calls.clear()
    ffmpeg_sim.fail_encoders = {"h264_nvenc"}
    with pytest.raises(media_service.MediaProcessingError):
        render(media_file, encoder="h264_nvenc")
    assert len(ffmpeg_sim.calls) == 1  # no fallback when the encoder is explicit

    ffmpeg_sim.calls.clear()
    _, third = render(media_file, encoder="libx264")
    cleanup.extend(
        [ffmpeg_sim.root / third["output_rel_path"], ffmpeg_sim.root / third["subtitle_rel_path"]]
    )
    assert third["encoder_used"] == "libx264" and len(ffmpeg_sim.calls) == 1


def test_render_failure_cleans_temp_and_subtitles(ffmpeg_sim, media_file):
    ffmpeg_sim.fail_encoders = {"h264_nvenc", "libx264"}
    clip_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
    with pytest.raises(media_service.MediaProcessingError) as error:
        render_clip_video(clip_id, job_id, media_file(), 0.5, 4.0, EXPECTED_SRT, "auto")
    assert "could not render" in error.value.message and "libx264" in error.value.message
    assert len(ffmpeg_sim.calls) == 2
    root = ffmpeg_sim.root
    assert not (root / f"processing/{job_id}.mp4").exists()
    assert not (root / f"completed/{clip_id}.srt").exists()
    assert not (root / f"completed/{clip_id}.mp4").exists()


def test_render_without_subtitles_or_audio(ffmpeg_sim, media_file, cleanup):
    ffmpeg_sim.source_info = {"duration_seconds": 5.0, "has_audio": False, "has_video": True}
    params, result = render(media_file, subtitle_text=None, encoder="libx264")
    cleanup.append(ffmpeg_sim.root / result["output_rel_path"])
    args = ffmpeg_sim.calls[0][0]
    assert "subtitles" not in args[args.index("-vf") + 1] and "-an" in args
    assert result["subtitle_rel_path"] is None and result["has_subtitles"] is False
    assert result["has_audio"] is False
    assert not (ffmpeg_sim.root / f"completed/{params['clip_id']}.srt").exists()


def test_render_validates_range_and_streams(ffmpeg_sim, media_file):
    with pytest.raises(media_service.MediaProcessingError):
        render(media_file, start_sec=6.0, end_sec=8.0)  # start outside the duration
    with pytest.raises(media_service.MediaProcessingError):
        render(media_file, start_sec=1.0, end_sec=9.0)  # end outside the duration
    with pytest.raises(media_service.MediaProcessingError):
        render(media_file, start_sec=3.0, end_sec=3.0)
    ffmpeg_sim.source_info = {"duration_seconds": 5.0, "has_audio": True, "has_video": False}
    with pytest.raises(media_service.MediaProcessingError):
        render(media_file)
    assert ffmpeg_sim.calls == []


def test_render_overwrites_a_previous_render_atomically(ffmpeg_sim, media_file, cleanup):
    clip_id = str(uuid.uuid4())
    for job in (str(uuid.uuid4()), str(uuid.uuid4())):
        result = render_clip_video(clip_id, job, media_file(), 0.5, 4.0, None, "libx264")
    final = ffmpeg_sim.root / result["output_rel_path"]
    cleanup.append(final)
    assert final.is_file() and len(ffmpeg_sim.calls) == 2


def test_render_rejects_sources_outside_storage_and_missing_ffmpeg(
    ffmpeg_sim, media_file, monkeypatch, tmp_path
):
    outside = tmp_path / "v.mp4"
    outside.write_bytes(b"x")
    with pytest.raises(StorageError):
        render_clip_video(str(uuid.uuid4()), str(uuid.uuid4()), str(outside), 0, 1, None)
    monkeypatch.setattr(media_service, "resolve_binary", lambda name: None)
    with pytest.raises(media_service.MediaToolNotFoundError):
        render(media_file)


# --- endpoint POST /clips/{id}/render + worker ------------------------------------------------
TRANSCRIPT_BODY = {"model_name": "demo", "full_text": "intro hello world end", "segments": SEGMENTS}


@pytest.fixture
def fake_render(monkeypatch, cleanup):
    """Replace the real render: record arguments and leave an MP4 in storage/completed."""
    state = SimpleNamespace(calls=[], error=None)

    def fake(
        clip_id, job_id, source_file_path, start_sec, end_sec, subtitle_text=None, encoder=None
    ):
        state.calls.append(
            {
                "clip_id": clip_id,
                "source": source_file_path,
                "start": start_sec,
                "end": end_sec,
                "srt": subtitle_text,
            }
        )
        if state.error:
            raise state.error
        root = get_settings().storage_root
        output = root / "completed" / f"{clip_id}.mp4"
        output.write_bytes(b"FAKE-MP4-BYTES-0123456789")
        cleanup.append(output)
        srt_rel = None
        if subtitle_text:
            srt_rel = f"completed/{clip_id}.{get_settings().subtitle_format}"
            (root / srt_rel).write_text(subtitle_text, encoding="utf-8")
            cleanup.append(root / srt_rel)
        return {
            "output_rel_path": f"completed/{clip_id}.mp4",
            "subtitle_rel_path": srt_rel,
            "encoder_used": "h264_nvenc",
            "file_size_bytes": 25,
            "duration_seconds": end_sec - start_sec,
            "has_audio": True,
            "has_subtitles": srt_rel is not None,
        }

    monkeypatch.setattr(clip_render_service, "render_clip_video", fake)
    return state


def clip_setup(
    client, media_file, *, platform="tiktok", allowed=("tiktok",), transcript=True, **rights_over
):
    channel = make_channel(client, platform=platform)
    rights = make_rights(client, allowed_platforms=list(allowed), **rights_over)
    source = make_source(client, rights["id"], source_type="local_file", file_path=media_file())
    body = {
        "source_id": source["id"],
        "channel_id": channel["id"],
        "title": f"Clip {uid()}",
        "start_sec": 0.5,
        "end_sec": 4.0,
        "editorial_reason": "buen gancho",
    }
    if transcript:
        tr = client.post(f"{API}/transcripts", json={"source_id": source["id"], **TRANSCRIPT_BODY})
        assert tr.status_code == 201, tr.text
        body["transcript_id"] = tr.json()["id"]
    response = client.post(f"{API}/clips", json=body)
    assert response.status_code == 201, response.text
    return SimpleNamespace(clip=response.json(), source=source, channel=channel, rights=rights)


def render_request(client, clip_id):
    return client.post(f"{API}/clips/{clip_id}/render")


def get_clip(client, clip_id):
    return client.get(f"{API}/clips/{clip_id}").json()


def get_job(client, job_id):
    return client.get(f"{API}/jobs/{job_id}").json()


def test_render_endpoint_ends_in_review_with_subtitles_never_approved(
    client, media_file, fake_render
):
    setup = clip_setup(client, media_file)
    response = render_request(client, setup.clip["id"])
    assert response.status_code == 202
    queued = response.json()
    assert queued["job_type"] == "clip_render" and queued["status"] == "editing"
    assert queued["progress"] == 10 and queued["channel_id"] == setup.channel["id"]
    assert queued["source_id"] == setup.source["id"]
    assert queued["input_payload"] == {"clip_id": setup.clip["id"]}

    clip = get_clip(client, setup.clip["id"])
    assert clip["status"] == "review"  # mandatory human review
    assert clip["job_id"] == queued["id"]
    assert clip["output_path"] == f"completed/{clip['id']}.mp4"
    assert clip["subtitle_path"] == f"completed/{clip['id']}.srt"

    job = get_job(client, queued["id"])
    assert job["status"] == "review" and job["progress"] == 100
    assert job["completed_at"] and job["error_message"] is None
    assert job["output_payload"] == {
        "clip_id": clip["id"],
        "output_path": clip["output_path"],
        "subtitle_path": clip["subtitle_path"],
        "encoder_used": "h264_nvenc",
        "file_size_bytes": 25,
        "duration_seconds": 3.5,
        "has_audio": True,
        "has_subtitles": True,
    }
    (call,) = fake_render.calls
    assert call["srt"] == EXPECTED_SRT and (call["start"], call["end"]) == (0.5, 4.0)
    assert call["source"] == setup.source["file_path"]

    events = {
        log["event"] for log in client.get(f"{API}/logs", params={"entity_id": clip["id"]}).json()
    }
    assert {"clip.render_queued", "clip.render_started", "clip.render_completed"} <= events
    job_events = {
        log["event"] for log in client.get(f"{API}/logs", params={"entity_id": job["id"]}).json()
    }
    assert {"job.created", "job.status_changed"} <= job_events


def test_render_without_transcript_or_overlap_omits_subtitles(client, media_file, fake_render):
    plain = clip_setup(client, media_file, transcript=False)
    assert render_request(client, plain.clip["id"]).status_code == 202
    assert fake_render.calls[-1]["srt"] is None
    assert get_clip(client, plain.clip["id"])["subtitle_path"] is None

    far = clip_setup(client, media_file)
    client.patch(f"{API}/clips/{far.clip['id']}", json={"start_sec": 30, "end_sec": 40})
    assert render_request(client, far.clip["id"]).status_code == 202
    assert fake_render.calls[-1]["srt"] is None
    assert get_clip(client, far.clip["id"])["status"] == "review"


@pytest.mark.parametrize(
    "rights_over",
    [
        {"verification_status": "expired"},
        {"verification_status": "pending"},
        {"verification_status": "revoked"},
        {"valid_from": "2020-01-01T00:00:00+00:00", "valid_until": "2021-01-01T00:00:00+00:00"},
    ],
)
def test_render_blocked_by_invalid_rights_creates_nothing(
    client, media_file, fake_render, rights_over
):
    setup = clip_setup(client, media_file, **rights_over)
    response = render_request(client, setup.clip["id"])
    assert response.status_code == 409 and "rights" in response.json()["detail"]
    assert get_clip(client, setup.clip["id"])["status"] == "candidate"
    assert client.get(f"{API}/jobs", params={"source_id": setup.source["id"]}).json() == []
    assert [w["event"] for w in warning_logs(client, setup.clip["id"])] == ["clip.rights_blocked"]
    assert fake_render.calls == []


def test_render_blocked_without_rights_or_for_disallowed_platform(client, media_file, fake_render):
    channel = make_channel(client, platform="tiktok")
    source = make_source(client, source_type="local_file", file_path=media_file())  # without Rights
    clip = client.post(
        f"{API}/clips",
        json={
            "source_id": source["id"],
            "channel_id": channel["id"],
            "title": "t",
            "start_sec": 0,
            "end_sec": 2,
        },
    ).json()
    assert render_request(client, clip["id"]).status_code == 409

    setup = clip_setup(client, media_file, platform="tiktok", allowed=("youtube_shorts",))
    response = render_request(client, setup.clip["id"])
    assert response.status_code == 409 and "tiktok" in response.json()["detail"]
    assert [w["event"] for w in warning_logs(client, setup.clip["id"])] == ["clip.platform_blocked"]
    assert fake_render.calls == []


def test_render_requires_an_existing_source_file(client, media_file, fake_render):
    rights = make_rights(client, allowed_platforms=[])
    no_path = make_source(client, rights["id"])
    clip_a = client.post(
        f"{API}/clips",
        json={"source_id": no_path["id"], "title": "t", "start_sec": 0, "end_sec": 2},
    ).json()
    response = render_request(client, clip_a["id"])
    assert response.status_code == 422 and "file_path" in response.json()["detail"]

    missing = make_source(
        client, rights["id"], source_type="local_file", file_path=f"incoming/no_existe_{uid()}.mp4"
    )
    clip_b = client.post(
        f"{API}/clips",
        json={"source_id": missing["id"], "title": "t", "start_sec": 0, "end_sec": 2},
    ).json()
    response = render_request(client, clip_b["id"])
    assert response.status_code == 422 and "does not exist" in response.json()["detail"]
    assert get_clip(client, clip_b["id"])["status"] == "candidate"
    assert client.get(f"{API}/jobs", params={"source_id": missing["id"]}).json() == []
    assert render_request(client, str(uuid.uuid4())).status_code == 404


def test_render_rejects_clips_already_rendering_or_approved(client, media_file, fake_render):
    class Noop(JobDispatcher):
        def dispatch(self, job_id, background_tasks, task="x"):
            pass

    client.app.dependency_overrides[get_job_dispatcher] = lambda: Noop()
    setup = clip_setup(client, media_file)
    assert render_request(client, setup.clip["id"]).status_code == 202
    assert get_clip(client, setup.clip["id"])["status"] == "rendering"
    assert render_request(client, setup.clip["id"]).status_code == 409

    other = clip_setup(client, media_file)
    assert (
        client.patch(f"{API}/clips/{other.clip['id']}", json={"status": "approved"}).status_code
        == 200
    )
    response = render_request(client, other.clip["id"])
    assert response.status_code == 409
    assert get_clip(client, other.clip["id"])["status"] == "approved"


def test_render_failure_marks_job_and_clip_as_error(client, media_file, fake_render):
    fake_render.error = media_service.MediaProcessingError("ffmpeg could not render the clip")
    setup = clip_setup(client, media_file)
    job_id = render_request(client, setup.clip["id"]).json()["id"]
    job, clip = get_job(client, job_id), get_clip(client, setup.clip["id"])
    assert job["status"] == "error" and job["error_message"] == "ffmpeg could not render the clip"
    assert clip["status"] == "error" and clip["output_path"] is None
    error_logs = client.get(f"{API}/logs", params={"level": "error", "limit": 200}).json()
    events = {log["event"] for log in error_logs if log["entity_id"] in (job_id, clip["id"])}
    assert {"job.run_failed", "clip.render_failed"} <= events

    fake_render.error = None  # a clip in error can be retried
    assert render_request(client, setup.clip["id"]).status_code == 202
    assert get_clip(client, setup.clip["id"])["status"] == "review"


def test_unexpected_render_errors_do_not_leak_details(client, media_file, fake_render):
    fake_render.error = RuntimeError("failed in " + "C:" + "/secreto/ruta.mp4")
    setup = clip_setup(client, media_file)
    job = get_job(client, render_request(client, setup.clip["id"]).json()["id"])
    assert job["status"] == "error" and "RuntimeError" in job["error_message"]
    assert "secreto" not in job["error_message"]


def test_worker_rechecks_rights_when_the_job_runs(client, db_session, media_file, fake_render):
    class Noop(JobDispatcher):
        def dispatch(self, job_id, background_tasks, task="x"):
            pass

    client.app.dependency_overrides[get_job_dispatcher] = lambda: Noop()
    setup = clip_setup(client, media_file)
    job_id = render_request(client, setup.clip["id"]).json()["id"]
    client.patch(f"{API}/rights/{setup.rights['id']}", json={"verification_status": "revoked"})

    ctx = {"session_factory": lambda: nullcontext(db_session)}
    asyncio.run(run_clip_render_job(ctx, job_id))
    job, clip = get_job(client, job_id), get_clip(client, setup.clip["id"])
    assert job["status"] == "error" and "rights" in job["error_message"]
    assert clip["status"] == "error" and fake_render.calls == []
    assert "clip.rights_blocked" in {w["event"] for w in warning_logs(client, setup.clip["id"])}


def test_worker_handler_skips_missing_or_not_editing_jobs_and_bad_payload(
    client, db_session, media_file, fake_render
):
    ctx = {"session_factory": lambda: nullcontext(db_session)}
    asyncio.run(run_clip_render_job(ctx, str(uuid.uuid4())))
    received = make_job(client, job_type="clip_render")
    asyncio.run(run_clip_render_job(ctx, received["id"]))
    assert get_job(client, received["id"])["status"] == "received"
    assert "job.run_skipped" in {w["event"] for w in warning_logs(client, received["id"])}
    assert fake_render.calls == []

    from app.models import JobStatus
    from app.services import job_service

    bad = make_job(client, job_type="clip_render", input_payload={"clip_id": "not-a-uuid"})
    job_service.transition_job(db_session, uuid.UUID(bad["id"]), JobStatus.ANALYZING)
    job_service.transition_job(db_session, uuid.UUID(bad["id"]), JobStatus.CANDIDATE)
    job_service.transition_job(db_session, uuid.UUID(bad["id"]), JobStatus.EDITING)
    asyncio.run(run_clip_render_job(ctx, bad["id"]))
    stored = get_job(client, bad["id"])
    assert stored["status"] == "error" and "clip_id" in stored["error_message"]


def test_render_returns_503_and_marks_error_when_redis_is_down(
    client, db_session, media_file, fake_render
):
    unreachable = RedisSettings(host="127.0.0.1", port=1, conn_retries=0, conn_timeout=1)
    failing = ArqJobDispatcher(
        redis_settings=unreachable, session_factory=lambda: nullcontext(db_session)
    )
    client.app.dependency_overrides[get_job_dispatcher] = lambda: failing
    setup = clip_setup(client, media_file)
    response = render_request(client, setup.clip["id"])
    assert response.status_code == 503 and "Redis" in response.json()["detail"]
    assert get_clip(client, setup.clip["id"])["status"] == "error"
    (job,) = client.get(f"{API}/jobs", params={"source_id": setup.source["id"]}).json()
    assert job["status"] == "error" and "Redis" in job["error_message"]


# --- GET /clips/{id}/media -----------------------------------------------------------------------
def rendered_clip(client, media_file, fake_render):
    setup = clip_setup(client, media_file)
    assert render_request(client, setup.clip["id"]).status_code == 202
    return get_clip(client, setup.clip["id"])


def test_media_serves_the_rendered_mp4_inline(client, media_file, fake_render):
    clip = rendered_clip(client, media_file, fake_render)
    response = client.get(f"{API}/clips/{clip['id']}/media")
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-disposition"].startswith("inline")
    assert response.content == b"FAKE-MP4-BYTES-0123456789"
    ranged = client.get(f"{API}/clips/{clip['id']}/media", headers={"Range": "bytes=0-3"})
    assert ranged.status_code == 206 and ranged.content == b"FAKE"  # allows seeking in <video>


def test_media_404_without_render_or_when_file_is_gone(client, media_file, fake_render):
    setup = clip_setup(client, media_file)
    assert client.get(f"{API}/clips/{setup.clip['id']}/media").status_code == 404
    assert client.get(f"{API}/clips/{uuid.uuid4()}/media").status_code == 404

    clip = rendered_clip(client, media_file, fake_render)
    (get_settings().storage_root / clip["output_path"]).unlink()
    assert client.get(f"{API}/clips/{clip['id']}/media").status_code == 404


@pytest.mark.parametrize(
    "evil",
    [
        "../fuera.mp4",
        "completed/../../fuera.mp4",
        "C:" + chr(92) + "Windows" + chr(92) + "win.ini",
        "a|b.mp4",
    ],
)
def test_media_blocks_path_traversal(client, db_session, media_file, evil):
    setup = clip_setup(client, media_file)
    clip = db_session.get(Clip, uuid.UUID(setup.clip["id"]))
    clip.output_path = evil  # the API rejects these paths on write; here we simulate tampered data
    db_session.flush()
    response = client.get(f"{API}/clips/{setup.clip['id']}/media")
    assert response.status_code == 422


def test_patch_still_rejects_traversal_in_output_path(client, media_file):
    setup = clip_setup(client, media_file)
    response = client.patch(f"{API}/clips/{setup.clip['id']}", json={"output_path": "../x.mp4"})
    assert response.status_code == 422


# --- configuration ---------------------------------------------------------------------
def test_video_encoder_setting_is_validated_and_exposed(client):
    assert get_settings().ffmpeg_video_encoder in {"auto", "h264_nvenc", "libx264"}
    with pytest.raises(ValidationError):
        Settings(ffmpeg_video_encoder="hevc_nvenc")
    assert Settings(ffmpeg_video_encoder="libx264").ffmpeg_video_encoder == "libx264"
    data = client.get(f"{API}/settings").json()
    assert data["video_encoder"] == get_settings().ffmpeg_video_encoder


def test_no_shell_true_in_render_code():
    source = Path(clip_render_service.__file__).read_text(encoding="utf-8")
    assert "shell=True" not in source and "os.system" not in source
