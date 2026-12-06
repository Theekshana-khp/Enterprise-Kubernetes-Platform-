from datetime import datetime

from pydantic import BaseModel, Field


class GitHubStatusResponse(BaseModel):
    configured: bool
    connected: bool
    github_username: str | None = None
    github_user_id: int | None = None
    connected_at: datetime | None = None
    repository_count: int = 0


class GitHubRepositoryResponse(BaseModel):
    id: int
    name: str
    full_name: str
    owner: str
    description: str | None = None
    language: str | None = None
    private: bool
    default_branch: str
    clone_url: str | None = None
    html_url: str | None = None
    updated_at: datetime | None = None
    selected_branch: str | None = None
    project_id: int | None = None


class GitHubBranchResponse(BaseModel):
    name: str
    commit_sha: str
    protected: bool = False


class ConnectRepositoryRequest(BaseModel):
    owner: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    selected_branch: str = Field(min_length=1, max_length=255)
    project_id: int | None = None


class ConnectedRepositoryResponse(GitHubRepositoryResponse):
    connected_at: datetime | None = None
