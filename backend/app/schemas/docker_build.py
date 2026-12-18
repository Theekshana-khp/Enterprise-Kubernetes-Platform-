from datetime import datetime

from pydantic import BaseModel


class DockerBuildJobResponse(BaseModel):
    id: int
    repository_connection_id: int
    dockerfile_configuration_id: int
    image_tag: str
    image_id: str | None
    status: str
    logs: str
    log_resync: bool = False
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
