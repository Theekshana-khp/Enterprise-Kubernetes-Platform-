import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

import pytest
from fastapi import HTTPException

from app.api import dockerfiles
from app.api.repositories import get_repository
from app.database.base import Base
from app.database.connection import SessionLocal, engine
from app.models.dockerfile import DockerfileConfiguration
from app.models.github import ConnectedRepository, GitHubConnection
from app.models.repository_analysis import RepositoryAnalysis, RepositoryService
from app.models.user import User
from app.schemas.dockerfile import DockerfileApproveRequest, DockerfileEditRequest, DockerfileGenerateRequest, DockerfileSelectionRequest
from app.core.security import create_access_token

Base.metadata.create_all(bind=engine)


def make_repository(email: str, github_id: int):
    db = SessionLocal()
    user = User(full_name="Dockerfile Test", email=email, hashed_password="not-used-by-this-test")
    db.add(user); db.commit(); db.refresh(user)
    connection = GitHubConnection(user_id=user.id, github_user_id=github_id, github_username=f"user-{github_id}", installation_id=github_id, encrypted_access_token="encrypted", status="connected")
    db.add(connection); db.commit(); db.refresh(connection)
    repository = ConnectedRepository(user_id=user.id, github_connection_id=connection.id, repository_id=github_id, owner="example", name=f"repo-{github_id}", full_name=f"example/repo-{github_id}", clone_url="https://github.com/example/repo.git", html_url="https://github.com/example/repo", default_branch="main", selected_branch="main")
    db.add(repository); db.commit(); db.refresh(repository)
    result = (repository.id, user.id, github_id)
    db.close()
    return result


@pytest.fixture(autouse=True)
def clean_dockerfile_tables():
    Base.metadata.create_all(bind=engine)
    yield
    with engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM dockerfile_configurations")
        connection.exec_driver_sql("DELETE FROM repository_services")
        connection.exec_driver_sql("DELETE FROM repository_analysis")
        connection.exec_driver_sql("DELETE FROM connected_repositories")
        connection.exec_driver_sql("DELETE FROM github_connections")
        connection.exec_driver_sql("DELETE FROM users")


def test_scan_preserves_files_and_checks_repository_ownership(monkeypatch):
    repo_row_id, owner_id, github_id = make_repository("scan-owner@example.com", 731001)
    tree = {"tree": [
        {"path": "Dockerfile", "type": "blob", "sha": "root-blob", "size": 20},
        {"path": "services/api/Dockerfile.dev", "type": "blob", "sha": "api-blob", "size": 22},
        {"path": "README.md", "type": "blob", "sha": "readme", "size": 10},
    ]}
    contents = {"Dockerfile": "FROM python:3.12\n", "services/api/Dockerfile.dev": "FROM node:22\n"}
    monkeypatch.setattr(dockerfiles, "_tree", lambda repository: tree)
    monkeypatch.setattr(dockerfiles, "repository_file", lambda connection, owner, name, path, branch: contents.get(path))
    db = SessionLocal()
    owner = db.get(User, owner_id)
    result = dockerfiles.scan_dockerfiles(github_id, db, owner)
    assert {item.dockerfile_path for item in result} == set(contents)
    assert all(item.source_type == "EXISTING" for item in result)
    assert {item.dockerfile_content for item in result} == set(contents.values())
    assert len(dockerfiles.scan_dockerfiles(github_id, db, owner)) == 2
    contents["Dockerfile"] = "FROM alpine:3.20\n"
    dockerfiles.scan_dockerfiles(github_id, db, owner)
    contents["Dockerfile"] = "FROM python:3.12\n"
    rescanned = dockerfiles.scan_dockerfiles(github_id, db, owner)
    root_latest = next(item for item in rescanned if item.dockerfile_path == "Dockerfile")
    assert root_latest.version == 3

    other = User(full_name="Other User", email="scan-other@example.com", hashed_password="unused")
    db.add(other); db.commit(); db.refresh(other)
    with pytest.raises(HTTPException) as error:
        get_repository(db, other, github_id)
    assert error.value.status_code == 404
    db.close()


def test_generate_edit_validate_approve_and_select(monkeypatch):
    repo_row_id, owner_id, github_id = make_repository("generate-owner@example.com", 731003)
    db = SessionLocal()
    owner = db.get(User, owner_id)
    repository = db.get(ConnectedRepository, repo_row_id)
    analysis = RepositoryAnalysis(repository_connection_id=repository.id, status="completed", detected_languages=["Python"], detected_frameworks=["FastAPI"], build_tools=["pip"], project_structure={}, analysis_result={"branch": "main"})
    db.add(analysis); db.commit(); db.refresh(analysis)
    service = RepositoryService(analysis_id=analysis.id, service_name="api", service_path=".", language="Python", framework="FastAPI", build_tool="pip", detection_confidence=0.9, detection_evidence={})
    db.add(service); db.commit(); db.refresh(service)
    tree = {"tree": [{"path": "requirements.txt", "type": "blob", "sha": "req", "size": 15}, {"path": "main.py", "type": "blob", "sha": "main", "size": 35}]}
    contents = {"requirements.txt": "fastapi\nuvicorn\n", "main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}
    monkeypatch.setattr(dockerfiles, "_tree", lambda repository: tree)
    monkeypatch.setattr(dockerfiles, "repository_file", lambda connection, owner, name, path, branch: contents.get(path))

    generated = dockerfiles.generate(github_id, DockerfileGenerateRequest(service_id=service.id), db, owner)
    assert generated.source_type == "GENERATED"
    assert 'CMD ["uvicorn", "main:app"' in generated.dockerfile_content
    validated = dockerfiles.validate(github_id, generated.id, db, owner)
    assert validated.validation_status == "PASSED"
    with pytest.raises(HTTPException) as selection_error:
        dockerfiles.select_dockerfile(github_id, generated.id, DockerfileSelectionRequest(), db, owner)
    assert selection_error.value.status_code == 409
    approved = dockerfiles.approve(github_id, generated.id, DockerfileApproveRequest(), db, owner)
    assert approved.status == "APPROVED"
    selected = dockerfiles.select_dockerfile(github_id, generated.id, DockerfileSelectionRequest(), db, owner)
    assert selected.is_selected is True
    assert selected.selected_at is not None
    assert dockerfiles.selected_dockerfiles(github_id, db, owner) == [selected]

    edited = dockerfiles.edit_dockerfile(github_id, generated.id, DockerfileEditRequest(content="FROM python:3.12-slim\nUSER 10001\nCMD [\"python\", \"main.py\"]\n"), db, owner)
    history = dockerfiles.dockerfile_versions(github_id, generated.id, db, owner)
    assert edited.version == 2
    assert len(history) == 2
    db.close()


def test_improvement_returns_clear_unconfigured_provider_error():
    repo_row_id, owner_id, github_id = make_repository("improve-owner@example.com", 731004)
    db = SessionLocal()
    owner = db.get(User, owner_id)
    repo = db.get(ConnectedRepository, repo_row_id)
    item = DockerfileConfiguration(repository_connection_id=repo.id, created_by=repo.user_id, dockerfile_path="Dockerfile", dockerfile_name="Dockerfile", build_context_path=".", service_name=repo.name, branch_name="main", source_type="EXISTING", status="DETECTED", version=1, dockerfile_content="FROM alpine\n")
    db.add(item); db.commit(); db.refresh(item)
    with pytest.raises(HTTPException) as error:
        dockerfiles.improve(github_id, item.id, db, owner)
    assert error.value.status_code == 503
    assert "no AI provider is configured" in error.value.detail
    assert item.dockerfile_content == "FROM alpine\n"
    db.close()


def test_approval_requires_warning_acknowledgement():
    repo_row_id, owner_id, github_id = make_repository("warnings-owner@example.com", 731005)
    db = SessionLocal()
    owner = db.get(User, owner_id)
    repo = db.get(ConnectedRepository, repo_row_id)
    item = DockerfileConfiguration(repository_connection_id=repo.id, created_by=repo.user_id, dockerfile_path="Dockerfile", dockerfile_name="Dockerfile", build_context_path=".", service_name=repo.name, branch_name="main", source_type="GENERATED", status="VALIDATED", version=1, dockerfile_content="FROM python:latest\n", validation_status="WARNING", validation_result={"status": "WARNING", "warnings": ["Mutable base image tag"]})
    db.add(item); db.commit(); db.refresh(item)
    with pytest.raises(HTTPException) as error:
        dockerfiles.approve(github_id, item.id, DockerfileApproveRequest(acknowledge_warnings=False), db, owner)
    assert error.value.status_code == 409
    assert dockerfiles.approve(github_id, item.id, DockerfileApproveRequest(acknowledge_warnings=True), db, owner).status == "APPROVED"
    db.close()
