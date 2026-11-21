from fastapi import APIRouter

from app.api.v1 import channels, health, jobs, logs, overview, rights, sources

api_router = APIRouter(prefix="/api/v1")
for module in (health, overview, channels, rights, sources, jobs, logs):
    api_router.include_router(module.router)
