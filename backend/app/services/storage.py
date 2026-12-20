"""Safe utilities over STORAGE_ROOT (no file copying, with path traversal blocking)."""

import hashlib
from pathlib import Path
from typing import Any

from app.core.config import STORAGE_SUBDIRS, get_settings
from app.services.errors import BusinessValidationError

_FORBIDDEN_CHARS = set('<>"|?*\x00')
_CHUNK = 1024 * 1024


class StorageError(BusinessValidationError):
    """Invalid path, or outside STORAGE_ROOT."""


def _root(root: Path | None) -> Path:
    return (root or get_settings().storage_root).resolve()


def resolve_in_storage(path_str: str, root: Path | None = None) -> Path:
    """Resolve a path and guarantee it stays strictly inside STORAGE_ROOT."""
    base = _root(root)
    if not path_str or not path_str.strip():
        raise StorageError("The file path cannot be empty")
    if _FORBIDDEN_CHARS & set(path_str):
        raise StorageError("The path contains disallowed characters")
    # `\` is not a separator on POSIX: normalize so traversal checks behave the same everywhere.
    path_str = path_str.replace("\\", "/")
    raw = Path(path_str)
    if not raw.is_absolute() and ":" in path_str:
        raise StorageError("The path contains disallowed characters")
    try:
        candidate = (base / raw).resolve()
    except (OSError, ValueError) as exc:
        raise StorageError("Invalid path") from exc
    if candidate == base or not candidate.is_relative_to(base):
        raise StorageError("The path falls outside the allowed storage")
    return candidate


def to_relative(path: Path, root: Path | None = None) -> str:
    """Path relative to STORAGE_ROOT in posix format (never exposes system paths)."""
    return path.resolve().relative_to(_root(root)).as_posix()


def sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def file_info(path: Path) -> tuple[str, int] | None:
    """(sha256, size in bytes) if the file exists; None otherwise."""
    if not path.is_file():
        return None
    return sha256_of_file(path), path.stat().st_size


def storage_summary(root: Path | None = None) -> dict[str, Any]:
    """File and byte counts per folder (ignores .gitkeep)."""
    base = _root(root)
    folders: dict[str, dict[str, Any]] = {}
    total_files = 0
    total_bytes = 0
    for name in STORAGE_SUBDIRS:
        folder = base / name
        files = 0
        size = 0
        if folder.is_dir():
            for item in folder.rglob("*"):
                if item.is_file() and item.name != ".gitkeep":
                    files += 1
                    size += item.stat().st_size
        folders[name] = {"exists": folder.is_dir(), "files": files, "bytes": size}
        total_files += files
        total_bytes += size
    return {"folders": folders, "total_files": total_files, "total_bytes": total_bytes}
