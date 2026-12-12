from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DockerfileEditRequest(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)


class DockerfileGenerateRequest(BaseModel):
    service_id: int | None = None
    startup_command: str | None = Field(default=None, max_length=500)


class DockerfileSelectionRequest(BaseModel):
    acknowledge_warnings: bool = False


class DockerfileApproveRequest(BaseModel):
    acknowledge_warnings: bool = False


class DockerfileResponse(BaseModel):
    id: int
    repository_connection_id: int
    repository_analysis_id: int | None
    repository_service_id: int | None
    dockerfile_path: str
    dockerfile_name: str
    build_context_path: str
    service_name: str
    branch_name: str
    source_type: Literal["EXISTING", "GENERATED", "IMPROVED", "EDITED"]
    status: str
    version: int
    dockerfile_content: str
    file_size_bytes: int
    repository_blob_sha: str | None
    repository_commit_sha: str | None
    is_orbit_managed: bool
    is_selected: bool
    selected_at: datetime | None
    validation_status: str
    validation_result: dict
    validation_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
