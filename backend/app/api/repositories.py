from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database.connection import SessionLocal, get_db
from app.models.github import ConnectedRepository, GitHubConnection
from app.models.repository_analysis import RepositoryAnalysis, RepositoryBranch, RepositoryService
from app.models.user import User
from app.schemas.repository_analysis import AnalysisStartResponse, BranchSelectionRequest
from app.services.auth_service import get_current_user
from app.services.github_service import installation_repositories, repository_branches, repository_tree
from app.services.repository_analysis_service import analyze_repository

router = APIRouter(prefix="/repositories", tags=["Repository analysis"])


def get_repository(db: Session, user: User, repository_id: int) -> ConnectedRepository:
    repository = db.scalar(select(ConnectedRepository).where(ConnectedRepository.user_id == user.id, ConnectedRepository.repository_id == repository_id).options(joinedload(ConnectedRepository.github_connection)))
    if repository is None:
        raise HTTPException(status_code=404, detail="Repository is not connected to your ORBIT account")
    return repository


def serialize_service(service: RepositoryService) -> dict:
    return {"id": service.id, "service_name": service.service_name, "service_path": service.service_path, "language": service.language, "framework": service.framework, "build_tool": service.build_tool, "dockerfile_path": service.dockerfile_path, "entry_point": service.entry_point, "port": service.port, "detection_confidence": service.detection_confidence, "detection_evidence": service.detection_evidence}


def serialize_analysis(analysis: RepositoryAnalysis | None) -> dict | None:
    if analysis is None: return None
    return {"id": analysis.id, "status": analysis.status, "detected_languages": analysis.detected_languages, "detected_frameworks": analysis.detected_frameworks, "build_tools": analysis.build_tools, "has_dockerfile": analysis.has_dockerfile, "has_docker_compose": analysis.has_docker_compose, "has_github_actions": analysis.has_github_actions, "project_structure": analysis.project_structure, "analysis_result": analysis.analysis_result, "error_message": analysis.error_message, "analyzed_at": analysis.analyzed_at, "created_at": analysis.created_at, "services": [serialize_service(item) for item in analysis.services]}


def run_analysis(analysis_id: int, repository_id: int) -> None:
    db = SessionLocal()
    try:
        analysis = db.get(RepositoryAnalysis, analysis_id)
        repository = db.scalar(select(ConnectedRepository).where(ConnectedRepository.id == repository_id).options(joinedload(ConnectedRepository.github_connection)))
        if not analysis or not repository or not repository.github_connection:
            return
        analysis.status = "running"
        db.commit()
        result = analyze_repository(repository, repository.github_connection)
        analysis.status = "completed"
        analysis.detected_languages = result["detected_languages"]
        analysis.detected_frameworks = result["detected_frameworks"]
        analysis.build_tools = result["build_tools"]
        analysis.has_dockerfile = result["has_dockerfile"]
        analysis.has_docker_compose = result["has_docker_compose"]
        analysis.has_github_actions = result["has_github_actions"]
        analysis.project_structure = result["project_structure"]
        analysis.analysis_result = result
        analysis.analyzed_at = datetime.now(timezone.utc)
        analysis.error_message = None
        analysis.services = [RepositoryService(**item) for item in result["services"]]
        db.commit()
    except Exception as exc:
        db.rollback()
        analysis = db.get(RepositoryAnalysis, analysis_id)
        if analysis:
            analysis.status = "failed"
            analysis.error_message = str(exc)[:4000]
            analysis.analyzed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


def sync_branches(db: Session, repository: ConnectedRepository) -> list[RepositoryBranch]:
    cached = list(db.scalars(select(RepositoryBranch).where(RepositoryBranch.connected_repository_id == repository.id)).all())
    now = datetime.now(timezone.utc)
    if cached and all(item.last_synced_at and (now - (item.last_synced_at.replace(tzinfo=timezone.utc) if item.last_synced_at.tzinfo is None else item.last_synced_at)).total_seconds() < 300 for item in cached):
        return sorted(cached, key=lambda item: (not item.is_default, item.branch_name))
    remote = repository_branches(repository.github_connection, repository.owner, repository.name)
    current = {item.branch_name: item for item in repository.branches}
    for item in remote:
        name = item.get("name")
        if not name: continue
        branch = current.get(name) or RepositoryBranch(connected_repository_id=repository.id, branch_name=name, last_commit_sha=item.get("commit", {}).get("sha", ""))
        branch.is_default = name == repository.default_branch
        branch.last_commit_sha = item.get("commit", {}).get("sha", "")
        branch.last_synced_at = datetime.now(timezone.utc)
        if branch not in repository.branches: db.add(branch)
    db.commit()
    return list(db.scalars(select(RepositoryBranch).where(RepositoryBranch.connected_repository_id == repository.id).order_by(RepositoryBranch.is_default.desc(), RepositoryBranch.branch_name)).all())


@router.post("/{repository_id}/analyze", response_model=AnalysisStartResponse, status_code=status.HTTP_202_ACCEPTED)
def start_analysis(repository_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    running = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id, RepositoryAnalysis.status.in_(["pending", "running"])))
    if running: return AnalysisStartResponse(id=running.id, status=running.status)
    analysis = RepositoryAnalysis(repository_connection_id=repository.id, status="pending", detected_languages=[], detected_frameworks=[], build_tools=[], project_structure={}, analysis_result={})
    db.add(analysis); db.commit(); db.refresh(analysis)
    background_tasks.add_task(run_analysis, analysis.id, repository.id)
    return AnalysisStartResponse(id=analysis.id, status=analysis.status)


@router.get("/{repository_id}/analysis")
def latest_analysis(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    analysis = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id).order_by(RepositoryAnalysis.created_at.desc()).options(joinedload(RepositoryAnalysis.services)))
    return serialize_analysis(analysis)


@router.get("/{repository_id}/analyses")
def analysis_history(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    analyses = db.scalars(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id).order_by(RepositoryAnalysis.created_at.desc())).all()
    return [serialize_analysis(item) for item in analyses]


@router.get("/{repository_id}/services")
def detected_services(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    analysis = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id, RepositoryAnalysis.status == "completed").order_by(RepositoryAnalysis.created_at.desc()).options(joinedload(RepositoryAnalysis.services)))
    return [] if not analysis else [serialize_service(item) for item in analysis.services]


@router.get("/{repository_id}/branches")
def repository_branches_endpoint(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    return [{"id": item.id, "branch_name": item.branch_name, "is_default": item.is_default, "last_commit_sha": item.last_commit_sha, "last_synced_at": item.last_synced_at} for item in sync_branches(db, repository)]


@router.patch("/{repository_id}/branch")
def select_branch(repository_id: int, payload: BranchSelectionRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    available = sync_branches(db, repository)
    if not any(item.branch_name == payload.branch_name for item in available): raise HTTPException(status_code=422, detail="Selected branch is not available in this repository")
    repository.selected_branch = payload.branch_name
    db.commit()
    return {"selected_branch": repository.selected_branch}


@router.get("/{repository_id}/details")
def repository_details(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    analysis = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id).order_by(RepositoryAnalysis.created_at.desc()).options(joinedload(RepositoryAnalysis.services)))
    return {"repository": {"id": repository.repository_id, "connection_id": repository.id, "name": repository.name, "full_name": repository.full_name, "owner": repository.owner, "description": repository.description, "language": repository.language, "private": repository.private, "default_branch": repository.default_branch, "selected_branch": repository.selected_branch, "html_url": repository.html_url, "updated_at": repository.updated_at, "connected_at": repository.connected_at}, "latest_analysis": serialize_analysis(analysis)}
