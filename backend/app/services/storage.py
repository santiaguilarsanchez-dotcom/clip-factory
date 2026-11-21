"""Utilidades seguras sobre STORAGE_ROOT (sin copiar archivos, con bloqueo de path traversal)."""

import hashlib
from pathlib import Path
from typing import Any

from app.core.config import STORAGE_SUBDIRS, get_settings
from app.services.errors import BusinessValidationError

_FORBIDDEN_CHARS = set('<>"|?*\x00')
_CHUNK = 1024 * 1024


class StorageError(BusinessValidationError):
    """Ruta inválida o fuera de STORAGE_ROOT."""


def _root(root: Path | None) -> Path:
    return (root or get_settings().storage_root).resolve()


def resolve_in_storage(path_str: str, root: Path | None = None) -> Path:
    """Resuelve una ruta y garantiza que quede estrictamente dentro de STORAGE_ROOT."""
    base = _root(root)
    if not path_str or not path_str.strip():
        raise StorageError("La ruta del archivo no puede estar vacía")
    if _FORBIDDEN_CHARS & set(path_str):
        raise StorageError("La ruta contiene caracteres no permitidos")
    raw = Path(path_str)
    if not raw.is_absolute() and ":" in path_str:
        raise StorageError("La ruta contiene caracteres no permitidos")
    try:
        candidate = (base / raw).resolve()
    except (OSError, ValueError) as exc:
        raise StorageError("Ruta inválida") from exc
    if candidate == base or not candidate.is_relative_to(base):
        raise StorageError("La ruta queda fuera del almacenamiento permitido")
    return candidate


def to_relative(path: Path, root: Path | None = None) -> str:
    """Ruta relativa a STORAGE_ROOT en formato posix (nunca expone rutas del sistema)."""
    return path.resolve().relative_to(_root(root)).as_posix()


def sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def file_info(path: Path) -> tuple[str, int] | None:
    """(sha256, tamaño en bytes) si el archivo existe; None en caso contrario."""
    if not path.is_file():
        return None
    return sha256_of_file(path), path.stat().st_size


def storage_summary(root: Path | None = None) -> dict[str, Any]:
    """Conteo de archivos y bytes por carpeta (ignora .gitkeep)."""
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
