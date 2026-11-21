from pydantic import BaseModel

from app.schemas.log import SystemLogRead


class ChannelCounts(BaseModel):
    total: int
    active: int
    paused: int
    archived: int


class HealthSummary(BaseModel):
    status: str
    checks: dict[str, str]


class OverviewResponse(BaseModel):
    channels: ChannelCounts
    sources_by_status: dict[str, int]
    jobs_by_status: dict[str, int]
    recent_logs: list[SystemLogRead]
    health: HealthSummary
