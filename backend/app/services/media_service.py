"""Media service: probing with ffprobe and audio extraction with ffmpeg.

The binaries ALWAYS run with argument lists and `shell=False`; input and output paths
must be inside STORAGE_ROOT.
"""

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.services import storage
from app.services.errors import BusinessValidationError, ServiceUnavailableError

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 60
EXTRACT_TIMEOUT_SECONDS = 1500
VERSION_TIMEOUT_SECONDS = 5
TOOL_CACHE_SECONDS = 60


class MediaToolNotFoundError(ServiceUnavailableError):
    """ffmpeg or ffprobe is not installed or cannot be found."""


class MediaProcessingError(BusinessValidationError):
    """The file is not valid media, or ffmpeg/ffprobe failed while processing it."""


def resolve_binary(configured: str) -> str | None:
    """Full path of the binary (PATH or explicit path), or None if it does not exist."""
    return shutil.which(configured)


def _require(configured: str, label: str, env_var: str) -> str:
    found = resolve_binary(configured)
    if found is None:
        raise MediaToolNotFoundError(
            f"{label} is not installed or is not on the PATH. "
            f"Install it or set its path in {env_var} (see docs/SETUP.md)."
        )
    return found


def _clean(text: str, limit: int = 300) -> str:
    """Summarize a tool's output without exposing absolute system paths."""
    cleaned = text.strip()
    root = str(get_settings().storage_root)
    for variant in (root, root.replace("\\", "/")):
        cleaned = cleaned.replace(variant, "<storage>")
    return cleaned[-limit:]


def _run(
    args: list[str], timeout: int, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 - argument list, shell=False
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaProcessingError(
            f"{Path(args[0]).stem} exceeded the maximum time ({timeout} s)"
        ) from exc
    except OSError as exc:
        raise MediaToolNotFoundError(
            f"Could not run {Path(args[0]).stem}: {type(exc).__name__}"
        ) from exc


def _first_stream(streams: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    return next((s for s in streams if s.get("codec_type") == kind), None)


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def probe_media(file_path: Path) -> dict[str, Any]:
    """Duration, codecs and resolution of the file (missing fields -> None)."""
    resolved = storage.resolve_in_storage(str(file_path))
    if not resolved.is_file():
        raise MediaProcessingError("The file does not exist in storage")
    ffprobe = _require(get_settings().ffprobe_bin, "ffprobe", "FFPROBE_BIN")
    result = _run(
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(resolved),
        ],
        PROBE_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise MediaProcessingError("ffprobe could not read the file (invalid format?)")
    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaProcessingError("ffprobe returned an invalid response") from exc

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    audio = _first_stream(streams, "audio")
    video = _first_stream(streams, "video")
    return {
        "duration_seconds": _to_float(fmt.get("duration")),
        "format_name": fmt.get("format_name"),
        "size_bytes": int(fmt["size"]) if str(fmt.get("size", "")).isdigit() else None,
        "has_audio": audio is not None,
        "has_video": video is not None,
        "audio": (
            {
                "codec": audio.get("codec_name"),
                "channels": audio.get("channels"),
                "sample_rate": _to_float(audio.get("sample_rate")),
            }
            if audio
            else None
        ),
        "video": (
            {
                "codec": video.get("codec_name"),
                "width": video.get("width"),
                "height": video.get("height"),
            }
            if video
            else None
        ),
    }


def extract_audio_wav(source_path: Path, output_wav_path: Path) -> Path:
    """Mono 16 kHz PCM s16le audio (Whisper's input format) in `output_wav_path`."""
    source = storage.resolve_in_storage(str(source_path))
    output = storage.resolve_in_storage(str(output_wav_path))
    if not source.is_file():
        raise MediaProcessingError("The source file does not exist in storage")
    ffmpeg = _require(get_settings().ffmpeg_bin, "ffmpeg", "FFMPEG_BIN")
    output.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = _run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        EXTRACT_TIMEOUT_SECONDS,
    )
    if result.returncode != 0 or not output.is_file():
        output.unlink(missing_ok=True)
        raise MediaProcessingError(
            f"ffmpeg could not extract the audio (code {result.returncode}): "
            f"{_clean(result.stderr)}"
        )
    logger.info("audio extracted seconds=%.2f", time.monotonic() - started)
    return output


# --- informational tool status (for /settings and /health) ---------------------------------
_tool_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _tool_status(configured: str) -> dict[str, Any]:
    path = resolve_binary(configured)
    if path is None:
        return {"available": False, "version": None}
    version = None
    try:
        result = _run([path, "-version"], VERSION_TIMEOUT_SECONDS)
        first_line = (result.stdout or "").splitlines()[0] if result.stdout else ""
        version = first_line.split(" Copyright")[0].strip() or None
    except (MediaProcessingError, MediaToolNotFoundError):
        pass
    return {"available": True, "version": version}


def tools_status(force: bool = False) -> dict[str, dict[str, Any]]:
    """Availability and version of ffmpeg/ffprobe (cached 60 s; no system paths)."""
    settings = get_settings()
    now = time.monotonic()
    result: dict[str, dict[str, Any]] = {}
    for name, configured in (("ffmpeg", settings.ffmpeg_bin), ("ffprobe", settings.ffprobe_bin)):
        cached = _tool_cache.get(configured)
        if force or cached is None or now - cached[0] > TOOL_CACHE_SECONDS:
            cached = (now, _tool_status(configured))
            _tool_cache[configured] = cached
        result[name] = cached[1]
    return result


def require_ffmpeg() -> str:
    """Path of the configured ffmpeg binary (503 if not installed)."""
    return _require(get_settings().ffmpeg_bin, "ffmpeg", "FFMPEG_BIN")


def run_tool(
    args: list[str], timeout: int, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a tool with an argument list and shell=False (internal use by services)."""
    return _run(args, timeout, cwd)


def clean_output(text: str) -> str:
    """Summarize a tool's output without exposing absolute system paths."""
    return _clean(text)
