"""Motor de render de clips: subtítulos SRT y video vertical 9:16 con FFmpeg (NVENC o x264).

FFmpeg se ejecuta SIEMPRE con lista de argumentos, `shell=False` y `cwd=STORAGE_ROOT`: las rutas
que recibe (incluida la del filtro `subtitles`) son relativas y con `/`, lo que evita el problema
clásico de Windows con `C:\\` y `:` dentro de un filtro de FFmpeg.
"""

import logging
import os
import re
import time
from typing import Any

from app.core.config import get_settings
from app.services import media_service, storage
from app.services.media_service import MediaProcessingError

logger = logging.getLogger(__name__)

RENDER_TIMEOUT_SECONDS = 1700  # por debajo del job_timeout del worker (1800 s)
TARGET_WIDTH, TARGET_HEIGHT = 1080, 1920
VIDEO_FILTER = (
    f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,"
    f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}"
)
AUDIO_FILTER = "loudnorm=I=-14:TP=-1.5:LRA=11"


def subtitle_style() -> str:
    """ASS `force_style`: white text with a black outline, bottom-centered. Font and size come
    from settings (SUBTITLE_FONT, SUBTITLE_FONT_SIZE)."""
    s = get_settings()
    return (
        f"FontName={s.subtitle_font},FontSize={s.subtitle_font_size},Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=60"
    )


_SAFE_REL_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")


# --- subtítulos ----------------------------------------------------------------------------
def format_srt_timestamp(seconds: float) -> str:
    """Segundos → `HH:MM:SS,mmm` (SRT estándar)."""
    total_ms = max(0, round(seconds * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def generate_clip_srt(segments: list[dict[str, Any]], start_sec: float, end_sec: float) -> str:
    """SRT de los segmentos que se solapan con [start_sec, end_sec], relativo al inicio del clip.

    Devuelve "" si no hay segmentos en el rango (el render omite entonces los subtítulos).
    """
    length = end_sec - start_sec
    entries: list[str] = []
    for segment in segments or []:
        try:
            seg_start, seg_end = float(segment["start"]), float(segment["end"])
        except (KeyError, TypeError, ValueError):
            continue
        text = str(segment.get("text", "")).strip()
        if not text or seg_end <= start_sec or seg_start >= end_sec:
            continue
        rel_start = max(seg_start, start_sec) - start_sec
        rel_end = min(seg_end, end_sec) - start_sec
        rel_start, rel_end = max(0.0, rel_start), min(length, rel_end)
        if rel_end <= rel_start:
            continue
        entries.append(
            f"{len(entries) + 1}\n"
            f"{format_srt_timestamp(rel_start)} --> {format_srt_timestamp(rel_end)}\n"
            f"{text}\n"
        )
    return "\n".join(entries)


# --- render --------------------------------------------------------------------------------
def encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p5",
            "-cq",
            "21",
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    if encoder == "libx264":
        return ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p"]
    raise MediaProcessingError(f"Codificador de video no soportado: {encoder}")


def _encoder_sequence(requested: str) -> list[str]:
    return ["h264_nvenc", "libx264"] if requested == "auto" else [requested]


def build_ffmpeg_args(
    ffmpeg: str,
    source_rel: str,
    output_rel: str,
    start_sec: float,
    end_sec: float,
    encoder: str,
    has_audio: bool,
    subtitle_rel: str | None,
) -> list[str]:
    video_filter = VIDEO_FILTER
    if subtitle_rel:
        if not _SAFE_REL_PATH.match(subtitle_rel):
            raise MediaProcessingError("Ruta de subtítulos no válida")
        video_filter += f",subtitles='{subtitle_rel}':force_style='{subtitle_style()}'"
    args = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{end_sec - start_sec:.3f}",
        "-i",
        source_rel,
        "-vf",
        video_filter,
    ]
    args += ["-af", AUDIO_FILTER] if has_audio else ["-an"]
    args += encoder_args(encoder)
    if has_audio:
        # loudnorm resamplea internamente; fijar 48 kHz mantiene el MP4 compatible con navegadores.
        args += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    args += ["-movflags", "+faststart", output_rel]
    return args


def render_clip_video(
    clip_id: str,
    job_id: str,
    source_file_path: str,
    start_sec: float,
    end_sec: float,
    srt_text: str | None = None,
    encoder: str | None = None,
) -> dict[str, Any]:
    """Renderiza el clip a 1080x1920 (MP4, +faststart) en `completed/{clip_id}.mp4`.

    Se escribe primero en `processing/{job_id}.mp4` y se mueve de forma atómica; el temporal
    se elimina siempre. Devuelve rutas relativas, codificador usado, tamaño y duración.
    """
    if end_sec <= start_sec:
        raise MediaProcessingError("end_sec debe ser mayor que start_sec")
    settings = get_settings()
    root = settings.storage_root

    source = storage.resolve_in_storage(source_file_path)
    if not source.is_file():
        raise MediaProcessingError("El archivo de la fuente no existe en el almacenamiento")
    source_rel = storage.to_relative(source)
    temp_rel = f"processing/{job_id}.mp4"
    final_rel = f"completed/{clip_id}.mp4"
    srt_rel = f"completed/{clip_id}.srt" if srt_text and srt_text.strip() else None
    temp_path = storage.resolve_in_storage(temp_rel)
    final_path = storage.resolve_in_storage(final_rel)

    info = media_service.probe_media(source)
    if not info["has_video"]:
        raise MediaProcessingError("La fuente no contiene pista de video")
    source_duration = info["duration_seconds"]
    if source_duration is not None:
        if start_sec >= source_duration:
            raise MediaProcessingError("El inicio del clip supera la duración del video")
        if end_sec > source_duration + 0.5:
            raise MediaProcessingError("El fin del clip supera la duración del video")
    has_audio = bool(info["has_audio"])
    ffmpeg = media_service.require_ffmpeg()

    temp_path.parent.mkdir(parents=True, exist_ok=True)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path = storage.resolve_in_storage(srt_rel) if srt_rel else None
    started = time.monotonic()
    encoder_used: str | None = None
    last_error = ""
    try:
        if srt_path is not None and srt_text:
            srt_path.write_text(srt_text, encoding="utf-8")
        candidates = _encoder_sequence(encoder or settings.ffmpeg_video_encoder)
        for index, candidate in enumerate(candidates):
            args = build_ffmpeg_args(
                ffmpeg, source_rel, temp_rel, start_sec, end_sec, candidate, has_audio, srt_rel
            )
            result = media_service.run_tool(args, RENDER_TIMEOUT_SECONDS, cwd=root)
            if result.returncode == 0 and temp_path.is_file():
                encoder_used = candidate
                break
            last_error = media_service.clean_output(result.stderr or "")
            temp_path.unlink(missing_ok=True)
            if index + 1 < len(candidates):
                logger.warning("encoder failed, falling back encoder=%s", candidate)
        if encoder_used is None:
            raise MediaProcessingError(f"ffmpeg no pudo renderizar el clip: {last_error}")

        output_info = media_service.probe_media(temp_path)
        size = temp_path.stat().st_size
        os.replace(temp_path, final_path)  # movimiento atómico dentro del mismo volumen
    except Exception:
        if srt_path is not None:
            srt_path.unlink(missing_ok=True)
        raise
    finally:
        temp_path.unlink(missing_ok=True)

    logger.info(
        "clip rendered encoder=%s seconds=%.1f size=%s",
        encoder_used,
        time.monotonic() - started,
        size,
    )
    return {
        "output_rel_path": final_rel,
        "subtitle_rel_path": srt_rel,
        "encoder_used": encoder_used,
        "file_size_bytes": size,
        "duration_seconds": round(float(output_info["duration_seconds"] or 0.0), 3),
        "has_audio": has_audio,
        "has_subtitles": srt_rel is not None,
    }
