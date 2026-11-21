import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models import LogLevel


class SystemLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    level: LogLevel
    event: str
    component: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    message: str
    metadata_json: dict[str, Any]
    created_at: datetime
