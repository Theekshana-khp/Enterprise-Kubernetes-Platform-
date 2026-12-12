from datetime import datetime, timezone
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.api.repositories import get_repository
from app.database.connection import get_db
from app.models.dockerfile import DockerfileConfiguration
from app.models.github import ConnectedRepository
from app.models.repository_analysis import RepositoryAnalysis, RepositoryBranch, RepositoryService
from app.models.user import User
from app.schemas.dockerfile import DockerfileApproveRequest, DockerfileEditRequest, DockerfileGenerateRequest, DockerfileResponse, DockerfileSelectionRequest
from app.services.auth_service import get_current_user
from app.services.dockerfile_service import MAX_FILE_BYTES, find_dockerfiles, generate_dockerfile, next_version, service_for_path, validate_dockerfile
from app.services.github_service import repository_file, repository_tree

router = APIRouter(prefix="/repositories", tags=["Dockerfile management"])


def _latest_analysis(db: Session, repository: ConnectedRepository) -> RepositoryAnalysis | None:
    return db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id).order_by(RepositoryAnalysis.created_at.desc()).options(joinedload(RepositoryAnalysis.services)))


def _config(db: Session, repository: ConnectedRepository, config_id: int) -> DockerfileConfiguration:
    item = db.scalar(select(DockerfileConfiguration).where(DockerfileConfiguration.id == config_id, DockerfileConfiguration.repository_connection_id == repository.id))
    if item is None:
        raise HTTPException(status_code=404, detail="Dockerfile configuration was not found")
    return item


def _tree(repository: ConnectedRepository) -> dict:
    return repository_tree(repository.github_connection, repository.owner, repository.name, repository.selected_branch)


def _file_index(tree: dict) -> set[str]:
    return {item["path"] for item in tree.get("tree", []) if item.get("type") == "blob" and isinstance(item.get("path"), str)}


def _new_version(db: Session, repository: ConnectedRepository, user: User, *, path: str, name: str, service_name: str, context_path: str, analysis: RepositoryAnalysis | None, service: RepositoryService | None, content: str, source: str, status_name: str, blob_sha: str | None = None) -> DockerfileConfiguration:
    previous = list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.dockerfile_path == path, DockerfileConfiguration.branch_name == repository.selected_branch)).all())
    branch = db.scalar(select(RepositoryBranch).where(RepositoryBranch.connected_repository_id == repository.id, RepositoryBranch.branch_name == repository.selected_branch))
    item = DockerfileConfiguration(repository_connection_id=repository.id, repository_analysis_id=analysis.id if analysis else None, repository_service_id=service.id if service else None, created_by=user.id, dockerfile_path=path, dockerfile_name=name, build_context_path=context_path, service_name=service_name, branch_name=repository.selected_branch, source_type=source, status=status_name, version=next_version(previous, path, repository.selected_branch), dockerfile_content=content, file_size_bytes=len(content.encode("utf-8")), repository_blob_sha=blob_sha, repository_commit_sha=branch.last_commit_sha if branch else None, is_selected=False, validation_status="NOT_VALIDATED", validation_result={})
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        item.version = next_version(list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.dockerfile_path == path, DockerfileConfiguration.branch_name == repository.selected_branch)).all()), path, repository.selected_branch)
        db.add(item)
        db.commit()
    db.refresh(item)
    return item


def _path_for_service(service_path: str, name: str = "Dockerfile") -> str:
    return name if service_path == "." else f"{service_path.rstrip('/')}/{name}"


@router.post("/{repository_id}/dockerfiles/scan", response_model=list[DockerfileResponse])
def scan_dockerfiles(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    tree = _tree(repository)
    if tree.get("truncated"):
        raise HTTPException(status_code=413, detail="GitHub truncated this repository tree. ORBIT cannot safely confirm that every Dockerfile was scanned.")
    found = find_dockerfiles(tree)
    analysis = _latest_analysis(db, repository)
    services = analysis.services if analysis and analysis.status == "completed" else []
    branch = db.scalar(select(RepositoryBranch).where(RepositoryBranch.connected_repository_id == repository.id, RepositoryBranch.branch_name == repository.selected_branch))
    existing = list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.branch_name == repository.selected_branch)).all())
    detected_paths = {item["path"] for item in found}
    for item in found:
        path = item["path"]
        content = repository_file(repository.github_connection, repository.owner, repository.name, path, repository.selected_branch)
        if content is None:
            continue
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"Dockerfile {path} exceeds the 100 KB inspection limit")
        service, service_name, context_path = service_for_path(path, services, repository.name)
        previous_existing = [entry for entry in existing if entry.dockerfile_path == path and entry.source_type == "EXISTING"]
        current = max(previous_existing, key=lambda entry: entry.version, default=None)
        if current and current.dockerfile_content == content:
            current.repository_blob_sha = item.get("sha")
            if branch:
                if current.repository_commit_sha and current.repository_commit_sha != branch.last_commit_sha:
                    current.status = "DETECTED"
                    current.validation_status = "NOT_VALIDATED"
                    current.validation_result = {}
                    current.validation_at = None
                    current.is_selected = False
                    current.selected_at = None
                current.repository_commit_sha = branch.last_commit_sha
            if current.status == "STALE":
                current.status = "DETECTED"
                current.validation_status = "NOT_VALIDATED"
                current.validation_result = {}
                current.validation_at = None
                current.is_selected = False
                current.selected_at = None
            continue
        for old_version in existing:
            if old_version.dockerfile_path == path and old_version.status == "APPROVED":
                old_version.status = "STALE"
                old_version.is_selected = False
            old_version.selected_at = None
        _new_version(db, repository, current_user, path=path, name=PurePosixPath(path).name, service_name=service_name, context_path=context_path, analysis=analysis, service=service, content=content, source="EXISTING", status_name="DETECTED", blob_sha=item.get("sha"))
    for item in existing:
        if item.source_type == "EXISTING" and item.dockerfile_path not in detected_paths and item.status not in {"STALE", "FAILED"}:
            item.status = "STALE"
    db.commit()
    return list_dockerfiles(repository_id, db, current_user)


@router.get("/{repository_id}/dockerfiles", response_model=list[DockerfileResponse])
def list_dockerfiles(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    rows = db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.branch_name == repository.selected_branch).order_by(DockerfileConfiguration.dockerfile_path, DockerfileConfiguration.version.desc())).all()
    latest: dict[str, DockerfileConfiguration] = {}
    selected: dict[str, DockerfileConfiguration] = {}
    for row in rows:
        latest.setdefault(row.dockerfile_path, row)
        if row.is_selected:
            selected.setdefault(row.dockerfile_path, row)
    merged = {item.id: item for item in [*latest.values(), *selected.values()]}
    return list(merged.values())


@router.get("/{repository_id}/dockerfiles/selected", response_model=list[DockerfileResponse])
def selected_dockerfiles(repository_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    return list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.branch_name == repository.selected_branch, DockerfileConfiguration.is_selected.is_(True), DockerfileConfiguration.status == "APPROVED", DockerfileConfiguration.validation_status.in_(["PASSED", "WARNING"]))).all())


@router.get("/{repository_id}/dockerfiles/{dockerfile_id:int}", response_model=DockerfileResponse)
def get_dockerfile(repository_id: int, dockerfile_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    return _config(db, repository, dockerfile_id)


@router.post("/{repository_id}/dockerfiles/generate", response_model=DockerfileResponse, status_code=status.HTTP_201_CREATED)
def generate(repository_id: int, payload: DockerfileGenerateRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    analysis = _latest_analysis(db, repository)
    if analysis is None or analysis.status != "completed":
        raise HTTPException(status_code=409, detail="Run and complete repository analysis before generating Dockerfiles")
    if (analysis.analysis_result or {}).get("branch") != repository.selected_branch:
        raise HTTPException(status_code=409, detail="Run repository analysis for the selected branch before generating Dockerfiles")
    service = next((item for item in analysis.services if item.id == payload.service_id), None) if payload.service_id else None
    if payload.service_id and service is None:
        raise HTTPException(status_code=404, detail="Service was not found in the latest repository analysis")
    if service is None:
        if analysis.services:
            raise HTTPException(status_code=422, detail="Select a detected service before generating its Dockerfile")
        language = analysis.detected_languages[0] if len(analysis.detected_languages) == 1 else None
        service_name, service_path, framework = repository.name, ".", (analysis.detected_frameworks[0] if len(analysis.detected_frameworks) == 1 else None)
    else:
        language, framework, service_name, service_path = service.language, service.framework, service.service_name, service.service_path
    tree = _tree(repository)
    if tree.get("truncated"):
        raise HTTPException(status_code=413, detail="GitHub truncated this repository tree. ORBIT cannot safely validate all COPY and ADD paths.")
    paths = _file_index(tree)
    prefix = "" if service_path == "." else service_path.rstrip("/") + "/"
    candidate_names = {"package.json", "requirements.txt", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts", "go.mod", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", ".python-version", "runtime.txt", ".nvmrc", ".node-version", "vite.config.ts", "vite.config.js", "main.py", "app.py", "main.go", "index.js", "server.js", "mvnw", "gradlew"}
    files: dict[str, str] = {}
    for path in sorted(paths):
        if path.startswith(prefix) and PurePosixPath(path).name in candidate_names and path.count("/") <= (service_path.count("/") + 2):
            content = repository_file(repository.github_connection, repository.owner, repository.name, path, repository.selected_branch)
            if content is not None and len(content.encode("utf-8")) <= MAX_FILE_BYTES:
                files[path] = content
    content, missing = generate_dockerfile(service_name=service_name, service_path=service_path, language=language, framework=framework, files=files, startup_command=payload.startup_command)
    if missing:
        raise HTTPException(status_code=422, detail={"message": "More application information is needed before generating a Dockerfile.", "confirmation_required": missing})
    path = _path_for_service(service_path)
    return _new_version(db, repository, current_user, path=path, name=PurePosixPath(path).name, service_name=service_name, context_path=service_path, analysis=analysis, service=service, content=content or "", source="GENERATED", status_name="GENERATED")


@router.post("/{repository_id}/dockerfiles/{dockerfile_id}/improve", response_model=DockerfileResponse)
def improve(repository_id: int, dockerfile_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    _config(db, repository, dockerfile_id)
    raise HTTPException(status_code=503, detail="AI-assisted Dockerfile improvement is unavailable because no AI provider is configured. The original Dockerfile has been preserved.")


@router.put("/{repository_id}/dockerfiles/{dockerfile_id}", response_model=DockerfileResponse, status_code=status.HTTP_201_CREATED)
def edit_dockerfile(repository_id: int, dockerfile_id: int, payload: DockerfileEditRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    current = _config(db, repository, dockerfile_id)
    if current.branch_name != repository.selected_branch:
        raise HTTPException(status_code=409, detail="The selected repository branch changed. Rescan before editing this Dockerfile.")
    return _new_version(db, repository, current_user, path=current.dockerfile_path, name=current.dockerfile_name, service_name=current.service_name, context_path=current.build_context_path, analysis=db.get(RepositoryAnalysis, current.repository_analysis_id) if current.repository_analysis_id else None, service=db.get(RepositoryService, current.repository_service_id) if current.repository_service_id else None, content=payload.content, source="EDITED", status_name="DRAFT")


@router.post("/{repository_id}/dockerfiles/{dockerfile_id}/validate", response_model=DockerfileResponse)
def validate(repository_id: int, dockerfile_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    item = _config(db, repository, dockerfile_id)
    if item.branch_name != repository.selected_branch:
        raise HTTPException(status_code=409, detail="This Dockerfile targets a different branch. Rescan the selected branch before validation.")
    tree = _tree(repository)
    if item.source_type == "EXISTING":
        live_file = next((entry for entry in find_dockerfiles(tree) if entry.get("path") == item.dockerfile_path), None)
        if live_file is None or item.repository_blob_sha and live_file.get("sha") != item.repository_blob_sha:
            item.status = "STALE"
            item.is_selected = False
            item.selected_at = None
            db.commit()
            raise HTTPException(status_code=409, detail="The repository Dockerfile changed since this version was detected. Rescan the selected branch before validating.")
    result = validate_dockerfile(item.dockerfile_content, _file_index(tree), item.build_context_path)
    item.validation_result = result
    item.validation_status = result["status"]
    item.validation_at = datetime.now(timezone.utc)
    item.status = "FAILED" if result["status"] == "FAILED" else "VALIDATED"
    db.commit()
    db.refresh(item)
    return item


@router.post("/{repository_id}/dockerfiles/{dockerfile_id}/approve", response_model=DockerfileResponse)
def approve(repository_id: int, dockerfile_id: int, payload: DockerfileApproveRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    item = _config(db, repository, dockerfile_id)
    _ensure_approvable(db, repository, item, payload.acknowledge_warnings)
    item.status = "APPROVED"
    db.commit()
    db.refresh(item)
    return item


@router.post("/{repository_id}/dockerfiles/{dockerfile_id}/select", response_model=DockerfileResponse)
def select_dockerfile(repository_id: int, dockerfile_id: int, payload: DockerfileSelectionRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    item = _config(db, repository, dockerfile_id)
    _ensure_approvable(db, repository, item, payload.acknowledge_warnings)
    if item.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Approve this Dockerfile version before selecting it for the next build stage.")
    db.query(DockerfileConfiguration).filter(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.repository_service_id == item.repository_service_id, DockerfileConfiguration.branch_name == item.branch_name).update({DockerfileConfiguration.is_selected: False, DockerfileConfiguration.selected_at: None}, synchronize_session=False)
    item.is_selected = True
    item.selected_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Another Dockerfile was selected for this service. Refresh and try again.") from exc
    db.refresh(item)
    return item


def _ensure_approvable(db: Session, repository: ConnectedRepository, item: DockerfileConfiguration, acknowledge_warnings: bool) -> None:
    if item.branch_name != repository.selected_branch:
        raise HTTPException(status_code=409, detail="The repository branch changed. Rescan and revalidate before approval.")
    if item.validation_status == "NOT_VALIDATED":
        raise HTTPException(status_code=409, detail="Validate this Dockerfile before approval.")
    if item.validation_status == "FAILED":
        raise HTTPException(status_code=422, detail="Resolve Dockerfile validation errors before approval.")
    if item.validation_result.get("warnings") and not acknowledge_warnings:
        raise HTTPException(status_code=409, detail="Review and acknowledge validation warnings before approval.")
    if item.source_type != "EXISTING" and item.repository_analysis_id is not None:
        analysis = _latest_analysis(db, repository)
        if analysis is None or analysis.id != item.repository_analysis_id:
            raise HTTPException(status_code=409, detail="Repository analysis changed after this Dockerfile was generated. Regenerate or revalidate a current version before approval.")
    if item.source_type == "EXISTING":
        live_file = next((entry for entry in find_dockerfiles(_tree(repository)) if entry.get("path") == item.dockerfile_path), None)
        if live_file is None or item.repository_blob_sha and live_file.get("sha") != item.repository_blob_sha:
            item.status = "STALE"
            item.is_selected = False
            item.selected_at = None
            db.commit()
            raise HTTPException(status_code=409, detail="The repository Dockerfile changed after validation. Rescan and validate the current file before approval.")


@router.get("/{repository_id}/dockerfiles/{dockerfile_id}/versions", response_model=list[DockerfileResponse])
def dockerfile_versions(repository_id: int, dockerfile_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    item = _config(db, repository, dockerfile_id)
    return list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repository.id, DockerfileConfiguration.dockerfile_path == item.dockerfile_path, DockerfileConfiguration.branch_name == item.branch_name).order_by(DockerfileConfiguration.version)).all())
