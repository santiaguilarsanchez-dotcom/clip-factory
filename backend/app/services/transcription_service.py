"""Local transcription with faster-whisper (CTranslate2); CUDA on Windows without the Toolkit.

`faster_whisper` is imported lazily: importing this module is cheap and tests
can replace `transcribe_audio`/`_load_model` without downloading models.
"""

import importlib.util
import logging
import os
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from app.services import storage
from app.services.errors import AppError, BusinessValidationError

logger = logging.getLogger(__name__)

# `nvidia-*-cu12` packages that ship the CUDA DLLs as pip wheels.
CUDA_DLL_PACKAGES = ("nvidia.cublas", "nvidia.cudnn", "nvidia.cuda_nvrtc")

_dll_lock = threading.Lock()
_dll_state: dict[str, Any] = {"registered": False, "dirs": [], "handles": []}

_model_lock = threading.Lock()
_models: dict[tuple[str, str, str], Any] = {}
_transcribe_lock = threading.Lock()  # one job at a time per process: protects VRAM


class TranscriptionError(BusinessValidationError):
    """The audio could not be transcribed."""


def find_cuda_dll_dirs() -> list[Path]:
    """`bin/` folders of the nvidia-* wheels installed in the current environment."""
    found: list[Path] = []
    for package in CUDA_DLL_PACKAGES:
        try:
            spec = importlib.util.find_spec(package)
        except (ImportError, ValueError):
            spec = None
        if spec is None or not spec.submodule_search_locations:
            continue
        for location in spec.submodule_search_locations:
            candidate = Path(location) / "bin"
            if candidate.is_dir() and candidate not in found:
                found.append(candidate)
    return found


def register_cuda_dll_dirs() -> list[str]:
    """Register the cuBLAS/cuDNN DLLs (Windows only) so CTranslate2 can find them."""
    with _dll_lock:
        if _dll_state["registered"]:
            return list(_dll_state["dirs"])
        _dll_state["registered"] = True
        if os.name != "nt" or not hasattr(os, "add_dll_directory"):
            return []
        dirs = find_cuda_dll_dirs()
        for folder in dirs:
            _dll_state["handles"].append(os.add_dll_directory(str(folder)))
        if dirs:
            current = os.environ.get("PATH", "")
            os.environ["PATH"] = os.pathsep.join([*(str(d) for d in dirs), current])
        _dll_state["dirs"] = [d.name for d in dirs]
        logger.info("cuda dll dirs registered count=%s", len(dirs))
        return list(_dll_state["dirs"])


def cuda_runtime_installed() -> bool:
    """True if the nvidia-cublas/cudnn wheels are installed (does not test the GPU)."""
    return any(_spec_exists(p) for p in ("nvidia.cublas", "nvidia.cudnn"))


def _spec_exists(name: str) -> bool:
    """find_spec raises ModuleNotFoundError when a parent package (e.g. `nvidia`) is missing."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def load_wav_samples(wav_path: Path) -> "np.ndarray":
    """Read a PCM s16le mono 16 kHz WAV (output of `extract_audio_wav`) as float32 in [-1, 1].

    Decoded here, without PyAV: faster-whisper accepts the array directly, so the
    result does not depend on the installed PyAV version.
    """
    try:
        with wave.open(str(wav_path), "rb") as handle:
            channels, width, rate = (
                handle.getnchannels(),
                handle.getsampwidth(),
                handle.getframerate(),
            )
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError, OSError) as exc:
        raise TranscriptionError("The audio is not a valid WAV") from exc
    if (channels, width, rate) != (1, 2, 16000):
        raise TranscriptionError("The audio must be 16-bit PCM WAV, mono, at 16 kHz")
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def _default_compute_type(device: str, compute_type: str) -> str:
    if compute_type != "auto":
        return compute_type
    return "float16" if device == "cuda" else "int8"


def _load_model(model_name: str, device: str, compute_type: str) -> Any:
    """Load (and cache per process) a WhisperModel."""
    key = (model_name, device, compute_type)
    with _model_lock:
        if key not in _models:
            if device == "cuda":
                register_cuda_dll_dirs()
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            from faster_whisper import WhisperModel  # import perezoso

            started = time.monotonic()
            _models[key] = WhisperModel(model_name, device=device, compute_type=compute_type)
            logger.info(
                "whisper model loaded model=%s device=%s compute=%s seconds=%.1f",
                model_name,
                device,
                compute_type,
                time.monotonic() - started,
            )
        return _models[key]


def _run_transcription(
    model: Any, samples: "np.ndarray", language: str | None
) -> tuple[str | None, float | None, list[dict[str, Any]]]:
    segments_iter, info = model.transcribe(samples, language=language, beam_size=5)
    segments = [
        {
            "start": round(float(seg.start), 3),
            "end": round(float(seg.end), 3),
            "text": seg.text.strip(),
        }
        for seg in segments_iter
    ]
    duration = getattr(info, "duration", None)
    return (
        getattr(info, "language", None),
        round(float(duration), 3) if duration is not None else None,
        segments,
    )


def transcribe_audio(
    wav_path: Path,
    model_name: str,
    device: str,
    compute_type: str,
    language: str | None = None,
) -> dict[str, Any]:
    """Transcribe a WAV. `device="auto"` tries CUDA and cleanly falls back to CPU (int8)."""
    wav = storage.resolve_in_storage(str(wav_path))
    if not wav.is_file():
        raise TranscriptionError("The audio to transcribe does not exist in storage")
    samples = load_wav_samples(wav)

    if device == "auto":
        attempts = [("cuda", _default_compute_type("cuda", compute_type))]
        # If the requested compute_type does not work on CPU (e.g. float16), use int8.
        cpu_compute = compute_type if compute_type in ("int8", "float32") else "int8"
        attempts.append(("cpu", cpu_compute))
    else:
        attempts = [(device, _default_compute_type(device, compute_type))]

    last_error: Exception | None = None
    for device_try, compute_try in attempts:
        try:
            with _transcribe_lock:
                started = time.monotonic()
                model = _load_model(model_name, device_try, compute_try)
                detected, duration, segments = _run_transcription(model, samples, language)
                elapsed = time.monotonic() - started
        except Exception as exc:  # noqa: BLE001 - a missing CUDA can fail in several ways
            last_error = exc
            logger.warning(
                "transcription attempt failed device=%s error_type=%s",
                device_try,
                type(exc).__name__,
            )
            continue
        logger.info(
            "transcribed device=%s segments=%s seconds=%.1f", device_try, len(segments), elapsed
        )
        return {
            "language": detected,
            "duration_seconds": duration,
            "full_text": " ".join(s["text"] for s in segments if s["text"]).strip(),
            "segments": segments,
            "model_name": model_name,
            "device_used": device_try,
            "compute_type_used": compute_try,
        }

    detail = type(last_error).__name__ if last_error else "no detail"
    if isinstance(last_error, AppError):
        raise last_error
    raise TranscriptionError(f"Could not transcribe the audio ({detail})") from last_error
