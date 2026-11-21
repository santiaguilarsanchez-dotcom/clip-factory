from fastapi import APIRouter

from app.api.v1 import (
    channels,
    clips,
    health,
    jobs,
    logs,
    overview,
    rights,
    sources,
    transcripts,
)

api_router = APIRouter(prefix="/api/v1")
for module in (health, overview, channels, rights, sources, jobs, transcripts, clips, logs):
    api_router.include_router(module.router)
