from datetime import datetime

from pydantic import BaseModel


class DashboardOverview(BaseModel):
    total_projects: int
    active_deployments: int
    running_applications: int
    failed_deployments: int
    cluster_status: str = "NOT_CONNECTED"


class ProjectResponse(BaseModel):
    id: int
    name: str
    description: str | None = None
    repository_url: str | None = None
    branch: str | None = None
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ActivityResponse(BaseModel):
    id: str
    title: str
    detail: str
    type: str
    timestamp: datetime


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    repository_url: str | None = None
    branch: str | None = None
