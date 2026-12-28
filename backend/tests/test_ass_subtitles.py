"""ASS subtitles: timestamps, text escaping, presets, settings and the render pipeline."""

import shutil
import subprocess

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services.clip_render_service import (
    ASS_PRESETS,
    build_ffmpeg_args,
    escape_ass_text,
    format_ass_timestamp,
    generate_clip_ass,
    generate_clip_subtitles,
)

from .test_api import API
from .test_clip_render import (  # noqa: F401  (fixtures)
    SEGMENTS,
    cleanup,
    clip_setup,
    ffmpeg_sim,
    get_clip,
    media_file,
    render,
    render_request,
)


@pytest.fixture(autouse=True)
def ass_mode(monkeypatch):
    monkeypatch.setattr(get_settings(), "subtitle_format", "ass")
    monkeypatch.setattr(get_settings(), "subtitle_style_preset", "clean")


def make_settings(**over) -> Settings:
    return Settings(
        _env_file=None, postgres_db="x", postgres_user="x", postgres_password="x", **over
    )


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0:00:00.00"),
        (-1, "0:00:00.00"),
        (1.234, "0:00:01.23"),
        (59.999, "0:01:00.00"),
        (3599.999, "1:00:00.00"),
        (3661.5, "1:01:01.50"),
    ],
)
def test_ass_timestamp(seconds, expected):
    assert format_ass_timestamp(seconds) == expected


def test_escaping_neutralizes_tags_backslashes_and_newlines():
    assert escape_ass_text("{\\an8}hi") == "\\{\\\u2060an8\\}hi"
    assert escape_ass_text("a\\Nb") == "a\\\u2060Nb"
    assert escape_ass_text("a\nb\r\nc\u2028d") == "a\\Nb\\Nc\\Nd"


def test_transcript_cannot_inject_events_or_sections():
    hostile = "x\nDialogue: 0,0:00:00.00,0:00:09.00,Default,,0,0,0,,pwn\n[V4+ Styles]"
    ass = generate_clip_ass([{"start": 0, "end": 1, "text": hostile}], 0, 5)
    lines = ass.splitlines()
    assert sum(line.startswith("Dialogue:") for line in lines) == 1
    assert lines.count("[V4+ Styles]") == 1


@pytest.mark.parametrize("preset", ["clean", "bold", "boxed"])
def test_ass_structure_per_preset(monkeypatch, preset):
    monkeypatch.setattr(get_settings(), "subtitle_style_preset", preset)
    monkeypatch.setattr(get_settings(), "subtitle_font", "DejaVu Sans")
    monkeypatch.setattr(get_settings(), "subtitle_font_size", 12)
    lines = generate_clip_ass(SEGMENTS, 0.5, 4.0).splitlines()
    assert lines[:5] == [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 0",
    ]
    assert lines.index("[V4+ Styles]") < lines.index("[Events]")

    formats = [line for line in lines if line.startswith("Format:")]
    style = next(line for line in lines if line.startswith("Style:"))[7:].split(",")
    assert len(style) == len(formats[0].split(","))
    assert style[1] == "DejaVu Sans" and style[2] == ("100" if preset == "bold" else "80")
    assert style[3] == ASS_PRESETS[preset]["primary"]
    assert style[15] == ("3" if preset == "boxed" else "1")

    events = [line for line in lines if line.startswith("Dialogue:")]
    assert events[0] == "Dialogue: 0,0:00:00.00,0:00:00.50,Default,,0,0,0,,intro"
    assert len(events) == 3


def test_ass_is_empty_without_overlap_and_format_is_selectable(monkeypatch):
    assert generate_clip_ass(SEGMENTS, 10, 20) == ""
    assert generate_clip_subtitles(SEGMENTS, 0, 4).startswith("[Script Info]")
    monkeypatch.setattr(get_settings(), "subtitle_format", "srt")
    assert generate_clip_subtitles(SEGMENTS, 0, 4).startswith("1\n00:00:00,000")


def test_subtitle_settings_defaults_and_allowlist(monkeypatch):
    monkeypatch.delenv("SUBTITLE_FORMAT", raising=False)
    monkeypatch.delenv("SUBTITLE_STYLE_PRESET", raising=False)
    defaults = make_settings()
    assert (defaults.subtitle_format, defaults.subtitle_style_preset) == ("ass", "clean")
    for bad in ("vtt", "ASS", "ass';x", ""):
        with pytest.raises(ValidationError):
            make_settings(subtitle_format=bad)
    for bad in ("neon", "clean,Fontsize=1", "bold\n[Events]", ""):
        with pytest.raises(ValidationError):
            make_settings(subtitle_style_preset=bad)


def test_ffmpeg_filter_has_no_force_style_for_ass():
    args = build_ffmpeg_args(
        "ffmpeg", "incoming/v.mp4", "processing/j.mp4", 0, 1, "libx264", True, "completed/c.ass"
    )
    vf = args[args.index("-vf") + 1]
    assert vf.endswith(",subtitles='completed/c.ass'") and "force_style" not in vf


def test_render_writes_and_reports_a_relative_ass_path(ffmpeg_sim, media_file, cleanup):  # noqa: F811
    text = generate_clip_ass(SEGMENTS, 0.5, 4.0)
    params, result = render(media_file, subtitle_text=text, encoder="libx264")
    cleanup.append(ffmpeg_sim.root / result["output_rel_path"])
    assert result["subtitle_rel_path"] == f"completed/{params['clip_id']}.ass"
    path = ffmpeg_sim.root / result["subtitle_rel_path"]
    cleanup.append(path)
    assert path.read_text(encoding="utf-8") == text
    args = ffmpeg_sim.calls[0][0]
    assert f"subtitles='{result['subtitle_rel_path']}'" in args[args.index("-vf") + 1]


def test_endpoint_stores_the_ass_path_on_the_clip(client, ffmpeg_sim, media_file, cleanup):  # noqa: F811
    setup = clip_setup(client, media_file)
    assert render_request(client, setup.clip["id"]).status_code == 202
    clip = get_clip(client, setup.clip["id"])
    cleanup.extend(ffmpeg_sim.root / clip[key] for key in ("output_path", "subtitle_path"))
    assert clip["subtitle_path"] == f"completed/{clip['id']}.ass"
    assert (ffmpeg_sim.root / clip["subtitle_path"]).read_text("utf-8").startswith("[Script Info]")


def test_settings_endpoint_exposes_subtitle_options(client):
    data = client.get(f"{API}/settings").json()
    assert data["subtitle_format"] == "ass" and data["subtitle_style_preset"] == "clean"
    assert data["subtitle_style_presets"] == ["clean", "bold", "boxed"] == list(ASS_PRESETS)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
@pytest.mark.parametrize("preset", ["clean", "bold", "boxed"])
def test_real_ffmpeg_burns_the_generated_ass(monkeypatch, tmp_path, preset):
    monkeypatch.setattr(get_settings(), "subtitle_style_preset", preset)
    segments = [{"start": 0, "end": 1, "text": "Hola {\\b1} \\N mundo"}]
    (tmp_path / "s.ass").write_text(generate_clip_ass(segments, 0, 1), encoding="utf-8")

    def frame(vf: str) -> bytes:
        source = "color=c=gray:s=1080x1920:d=0.1"
        args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-vf", vf]
        args += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        return subprocess.run(args, cwd=tmp_path, capture_output=True, check=True).stdout

    assert frame("subtitles='s.ass'") != frame("null")
