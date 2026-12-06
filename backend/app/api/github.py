import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.connection import get_db
from app.models.github import ConnectedRepository, GitHubConnection, GitHubOAuthState
from app.models.project import Project
from app.models.user import User
from app.schemas.github import ConnectedRepositoryResponse, ConnectRepositoryRequest, GitHubBranchResponse, GitHubRepositoryResponse, GitHubStatusResponse
from app.services.auth_service import get_current_user
from app.services.github_service import decrypt_token, encrypt_token, exchange_code, github_configured, github_request, installation_repositories, installation_token, oauth_authorization_url, repository_branches, serialize_repository, state_digest, user_installations, user_profile

router = APIRouter(prefix="/github", tags=["GitHub"])


def connection_for(db: Session, user: User) -> GitHubConnection | None:
    return db.scalar(select(GitHubConnection).where(GitHubConnection.user_id == user.id))


def repository_response(repository: ConnectedRepository) -> ConnectedRepositoryResponse:
    return ConnectedRepositoryResponse(id=repository.repository_id, name=repository.name, full_name=repository.full_name, owner=repository.owner, description=repository.description, language=repository.language, private=repository.private, default_branch=repository.default_branch, clone_url=repository.clone_url, html_url=repository.html_url, updated_at=repository.updated_at, selected_branch=repository.selected_branch, project_id=repository.project_id, connected_at=repository.connected_at)


def github_timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


@router.get("/connect")
def connect_github(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not github_configured():
        raise HTTPException(
            status_code=503,
            detail="GitHub App is not configured"
        )

    db.execute(
        delete(GitHubOAuthState).where(
            GitHubOAuthState.user_id == current_user.id
        )
    )

    raw_state = secrets.token_urlsafe(32)

    db.add(
        GitHubOAuthState(
            user_id=current_user.id,
            state_hash=state_digest(raw_state),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
        )
    )

    db.commit()

    return {
        "authorization_url": oauth_authorization_url(raw_state)
    }


@router.get("/callback", include_in_schema=False)
def github_callback(code: str | None = None, state: str | None = None, installation_id: int | None = None, error: str | None = None, db: Session = Depends(get_db)):
    redirect_base = f"{settings.frontend_url.rstrip('/')}/repositories"
    if error or not code or not state:
        return RedirectResponse(f"{redirect_base}?github=error&message={quote(error or 'GitHub authorization was cancelled')}")
    oauth_state = db.scalar(select(GitHubOAuthState).where(GitHubOAuthState.state_hash == state_digest(state)))
    now = datetime.now(timezone.utc)
    if oauth_state is None or oauth_state.used_at is not None or oauth_state.expires_at < now:
        return RedirectResponse(f"{redirect_base}?github=error&message=Invalid+or+expired+authorization+state")
    oauth_state.used_at = now
    try:
        token_payload = exchange_code(code)
        user_token = token_payload["access_token"]
        github_user = user_profile(user_token)
        installations = user_installations(user_token)
        if not installations:
            raise ValueError("No GitHub App installation is available for this account")
        valid_installations = {int(item["id"]): item for item in installations}
        selected_installation_id = installation_id if installation_id in valid_installations else int(installations[0]["id"])
        existing = db.scalar(select(GitHubConnection).where(GitHubConnection.user_id == oauth_state.user_id))
        if existing:
            existing.github_user_id = int(github_user["id"])
            existing.github_username = github_user["login"]
            existing.installation_id = selected_installation_id
            existing.encrypted_access_token = encrypt_token(user_token)
            existing.status = "connected"
            existing.connected_at = now
        else:
            db.add(GitHubConnection(user_id=oauth_state.user_id, github_user_id=int(github_user["id"]), github_username=github_user["login"], installation_id=selected_installation_id, encrypted_access_token=encrypt_token(user_token), status="connected"))
        db.commit()
    except (HTTPException, ValueError, KeyError) as exc:
        db.rollback()
        message = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return RedirectResponse(f"{redirect_base}?github=error&message={quote(message)}")
    return RedirectResponse(f"{redirect_base}?github=connected")


@router.get("/status", response_model=GitHubStatusResponse)
def github_status(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    connection = connection_for(db, current_user)
    return GitHubStatusResponse(configured=github_configured(), connected=connection is not None and connection.status == "connected", github_username=connection.github_username if connection else None, github_user_id=connection.github_user_id if connection else None, connected_at=connection.connected_at if connection else None, repository_count=len(connection.repositories) if connection else 0)


@router.get("/repositories", response_model=list[GitHubRepositoryResponse])
def github_repositories(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    connection = connection_for(db, current_user)
    if not connection:
        return []
    try:
        repositories = installation_repositories(connection)
    except HTTPException as exc:
        if exc.status_code == 401:
            connection.status = "revoked"
            db.commit()
        raise
    connected_by_id = {item.repository_id: item for item in connection.repositories}
    return [GitHubRepositoryResponse(**serialize_repository(repository), selected_branch=connected_by_id[repository["id"]].selected_branch if repository["id"] in connected_by_id else None, project_id=connected_by_id[repository["id"]].project_id if repository["id"] in connected_by_id else None) for repository in repositories]


@router.get("/repositories/{owner}/{repo}/branches", response_model=list[GitHubBranchResponse])
def github_branches(owner: str, repo: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    connection = connection_for(db, current_user)
    if not connection:
        raise HTTPException(status_code=404, detail="Connect GitHub before selecting a repository")
    repositories = installation_repositories(connection)
    if not any(item.get("full_name", "").lower() == f"{owner}/{repo}".lower() for item in repositories):
        raise HTTPException(status_code=404, detail="Repository is not accessible by this GitHub installation")
    return [GitHubBranchResponse(name=item["name"], commit_sha=item.get("commit", {}).get("sha", ""), protected=item.get("protected", False)) for item in repository_branches(connection, owner, repo)]


@router.post("/repositories/connect", response_model=ConnectedRepositoryResponse)
def connect_repository(payload: ConnectRepositoryRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    connection = connection_for(db, current_user)
    if not connection:
        raise HTTPException(status_code=404, detail="Connect GitHub before saving a repository")
    repositories = installation_repositories(connection)
    repository = next((item for item in repositories if item.get("full_name", "").lower() == f"{payload.owner}/{payload.name}".lower()), None)
    if repository is None:
        raise HTTPException(status_code=403, detail="Repository is not accessible by your GitHub installation")
    branches = repository_branches(connection, payload.owner, payload.name)
    if not any(item["name"] == payload.selected_branch for item in branches):
        raise HTTPException(status_code=422, detail="Selected branch is not available in this repository")
    if payload.project_id is not None and db.scalar(select(Project).where(Project.id == payload.project_id, Project.created_by == current_user.id)) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    existing = db.scalar(select(ConnectedRepository).where(ConnectedRepository.user_id == current_user.id, ConnectedRepository.repository_id == repository["id"]))
    data = serialize_repository(repository)
    if existing:
        for key, value in data.items():
            if key == "updated_at":
                setattr(existing, key, github_timestamp(value))
            elif hasattr(existing, key):
                setattr(existing, key, value)
        existing.github_connection_id = connection.id
        existing.selected_branch = payload.selected_branch
        existing.project_id = payload.project_id
        saved = existing
    else:
        saved = ConnectedRepository(user_id=current_user.id, github_connection_id=connection.id, repository_id=repository["id"], owner=data["owner"], name=data["name"], full_name=data["full_name"], clone_url=data["clone_url"] or "", html_url=data["html_url"] or "", description=data["description"], language=data["language"], default_branch=data["default_branch"], selected_branch=payload.selected_branch, private=data["private"], project_id=payload.project_id, updated_at=github_timestamp(data["updated_at"]))
        db.add(saved)
    db.commit()
    db.refresh(saved)
    return repository_response(saved)


@router.delete("/disconnect", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_github(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    connection = connection_for(db, current_user)
    if connection:
        db.delete(connection)
        db.commit()
