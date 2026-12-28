from typing import Any

from pydantic import BaseModel


class IntegrationStatus(BaseModel):
    status: str
    detail: str


class EndpointPublic(BaseModel):
    host: str
    port: int


class DatabasePublic(EndpointPublic):
    name: str


class MediaToolStatus(BaseModel):
    available: bool
    version: str | None = None


class WhisperPublic(BaseModel):
    model: str
    device: str
    compute_type: str
    cuda_runtime_installed: bool


class AppSettingsPublic(BaseModel):
    """Non-sensitive settings only: never passwords, tokens or system paths."""

    app_name: str
    app_env: str
    version: str
    api_host: str
    api_port: int
    cors_origins: list[str]
    job_dispatcher_mode: str
    media_tools: dict[str, MediaToolStatus]
    video_encoder: str
    subtitle_format: str
    subtitle_style_preset: str
    subtitle_style_presets: list[str]
    whisper: WhisperPublic
    database: DatabasePublic
    redis: EndpointPublic
    storage: dict[str, Any]
    integrations: dict[str, IntegrationStatus]
