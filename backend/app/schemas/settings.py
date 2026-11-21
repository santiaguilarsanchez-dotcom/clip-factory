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


class AppSettingsPublic(BaseModel):
    """Solo configuración no sensible: nunca contraseñas, tokens ni rutas del sistema."""

    app_name: str
    app_env: str
    version: str
    api_host: str
    api_port: int
    cors_origins: list[str]
    job_dispatcher_mode: str
    database: DatabasePublic
    redis: EndpointPublic
    storage: dict[str, Any]
    integrations: dict[str, IntegrationStatus]
