"""Application settings, loaded from the .env file at the project root."""

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from arq.connections import RedisSettings

PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
STORAGE_SUBDIRS = ("incoming", "processing", "completed", "archive")
SubtitleFormat = Literal["srt", "ass"]
SubtitleStylePreset = Literal["clean", "bold", "boxed"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CLIP FACTORY"
    app_env: str = "development"

    api_host: str = "127.0.0.1"
    api_port: int = Field(8000, ge=1, le=65535)
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(5432, ge=1, le=65535)
    postgres_db: str
    postgres_user: str
    postgres_password: SecretStr

    redis_host: str = "127.0.0.1"
    redis_port: int = Field(6379, ge=1, le=65535)

    storage_root: Path = Path("./storage")

    # "arq": real queue on Redis (requires the worker). "background": FastAPI BackgroundTasks.
    job_dispatcher_mode: Literal["arq", "background"] = "arq"
    # A job in analyzing/editing with no update for this long, and not held by the queue, is
    # considered orphaned and moved to error by the worker.
    stale_job_timeout_seconds: int = Field(1800, gt=0)

    # Local transcription (faster-whisper) and media tools.
    whisper_model: str = Field("small", min_length=1, max_length=200)
    whisper_device: Literal["auto", "cuda", "cpu"] = "auto"
    whisper_compute_type: Literal["auto", "float16", "int8_float16", "int8", "float32"] = "auto"
    ffmpeg_bin: str = Field("ffmpeg", min_length=1, max_length=500)
    ffprobe_bin: str = Field("ffprobe", min_length=1, max_length=500)
    # auto: tries h264_nvenc (NVIDIA GPU) and falls back to libx264 (CPU) on failure.
    ffmpeg_video_encoder: Literal["auto", "h264_nvenc", "libx264"] = "auto"

    # Burned-in subtitles. The font is interpolated into an FFmpeg filter string, so only a
    # restricted character set is accepted (no quotes, commas, colons or backslashes).
    subtitle_font: str = Field("Arial", pattern=r"^[A-Za-z0-9 ._-]{1,100}$")
    subtitle_font_size: int = Field(12, ge=4, le=200)
    subtitle_format: SubtitleFormat = "ass"
    subtitle_style_preset: SubtitleStylePreset = "clean"  # only applies to "ass"

    @field_validator("api_host")
    @classmethod
    def _api_host_local_only(cls, value: str) -> str:
        if value not in LOCAL_HOSTS:
            raise ValueError("API_HOST must be local (127.0.0.1)")
        return value

    @field_validator("redis_host")
    @classmethod
    def _redis_host_local_only(cls, value: str) -> str:
        if value not in LOCAL_HOSTS:
            raise ValueError("REDIS_HOST must be local (127.0.0.1)")
        return value

    @field_validator("storage_root")
    @classmethod
    def _resolve_storage_root(cls, value: Path) -> Path:
        path = value if value.is_absolute() else PROJECT_ROOT / value
        return path.resolve()

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def database_url(self) -> str:
        """Connection URL (contains the password: never log or print it)."""
        password = quote_plus(self.postgres_password.get_secret_value())
        return (
            f"postgresql+psycopg://{quote_plus(self.postgres_user)}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    def arq_redis_settings(self, conn_retries: int = 5) -> "RedisSettings":
        """ARQ RedisSettings (local only). The worker retries the connection; the API tries once."""
        from arq.connections import RedisSettings

        return RedisSettings(
            host=self.redis_host,
            port=self.redis_port,
            conn_timeout=2,
            conn_retries=conn_retries,
            conn_retry_delay=1,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
