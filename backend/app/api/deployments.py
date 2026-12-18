from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.repositories import get_repository
from app.database.connection import get_db
from app.models.deployment import KubernetesClusterConnection, KubernetesConfiguration, LocalAgent
from app.models.docker_build import DockerBuildJob
from app.models.dockerfile import DockerfileConfiguration
from app.models.github import ConnectedRepository
from app.models.repository_analysis import RepositoryAnalysis
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.github_service import repository_file, repository_tree

router = APIRouter(tags=["Deployments and Kubernetes"])
COMPOSE_NAMES = {"compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"}
KUBE_NAMES = {"deployment.yaml", "deployment.yml", "service.yaml", "service.yml", "namespace.yaml", "namespace.yml", "configmap.yaml", "configmap.yml", "secret.yaml", "secret.yml", "ingress.yaml", "ingress.yml", "kustomization.yaml", "chart.yaml", "values.yaml"}


def _latest_analysis(db: Session, repo: ConnectedRepository):
    return db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repo.id).order_by(RepositoryAnalysis.created_at.desc()).options(joinedload(RepositoryAnalysis.services)))


def _repo_readiness(db: Session, repo: ConnectedRepository, cluster_connected: bool = False, deployed_ids: set[str] | None = None, failed_ids: set[str] | None = None) -> dict:
    analysis = _latest_analysis(db, repo)
    files = list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repo.id, DockerfileConfiguration.branch_name == repo.selected_branch)).all())
    selected = {item.repository_service_id: item for item in files if item.is_selected and item.status == "APPROVED"}
    builds = list(db.scalars(select(DockerBuildJob).where(DockerBuildJob.repository_connection_id == repo.id, DockerBuildJob.status == "SUCCEEDED").order_by(DockerBuildJob.finished_at.desc())).all())
    by_df = {}
    for item in builds:
        by_df.setdefault(item.dockerfile_configuration_id, item)
    services = []
    for service in (analysis.services if analysis and analysis.status == "completed" else []):
        df = selected.get(service.id)
        build = by_df.get(df.id) if df else None
        services.append({"id": service.id, "name": service.service_name, "path": service.service_path, "port": service.port, "dockerfile": df.dockerfile_path if df else None, "dockerfile_id": df.id if df else None, "image": build.image_tag if build else None, "build_id": build.id if build else None, "build_status": "SUCCEEDED" if build else ("REQUIRED" if df else "DOCKERFILE_REQUIRED"), "built_at": build.finished_at if build else None})
    configs = list(db.scalars(select(KubernetesConfiguration).where(KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.user_id == repo.user_id, KubernetesConfiguration.source != "COMPOSE_DRAFT").order_by(KubernetesConfiguration.created_at.desc())).all())
    config = next((c for c in configs if c.branch_name == repo.selected_branch), None)
    missing = []
    if not analysis or analysis.status != "completed": missing.append("Repository analysis is not complete")
    if not services: missing.append("No detected services are available")
    if any(not s["dockerfile"] for s in services): missing.append("An approved Dockerfile is required for every service")
    if any(not s["image"] for s in services): missing.append("Docker images have not been built successfully for every service")
    if not config: missing.append("Kubernetes configuration has not been saved")
    elif config.validation_status != "PASSED" or not config.approved_at: missing.append("Kubernetes configuration must pass validation and be approved")
    if not cluster_connected: missing.append("No supported local cluster connected")
    deployed_ids = deployed_ids or set()
    failed_ids = failed_ids or set()
    state = "Deployed" if str(repo.repository_id) in deployed_ids else "Deployment Failed" if str(repo.repository_id) in failed_ids else "Ready to Deploy" if not missing else "Docker Build Required" if any(not s["image"] for s in services) else "Kubernetes Configuration Required" if not config or config.validation_status != "PASSED" or not config.approved_at else "Not Ready"
    return {"repository_id": repo.repository_id, "connection_id": repo.id, "name": repo.name, "full_name": repo.full_name, "owner": repo.owner, "branch": repo.selected_branch, "updated_at": repo.updated_at, "services": services, "configuration": _serialize_config(config) if config else None, "status": state, "missing_requirements": missing}


def _serialize_config(config: KubernetesConfiguration | None):
    if config is None: return None
    return {"id": config.id, "repository_id": config.repository_connection_id, "branch": config.branch_name, "version": config.version, "files": config.files, "source": config.source, "validation_status": config.validation_status, "validation_result": config.validation_result, "approved": bool(config.approved_at), "created_at": config.created_at}


@router.get("/deployments/overview")
def deployment_overview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repositories = list(db.scalars(select(ConnectedRepository).where(ConnectedRepository.user_id == user.id, ConnectedRepository.selected_branch.is_not(None)).options(joinedload(ConnectedRepository.github_connection))).all())
    agent = db.scalar(select(LocalAgent).where(LocalAgent.user_id == user.id, LocalAgent.approved.is_(True), LocalAgent.status == "CONNECTED").order_by(LocalAgent.last_heartbeat_at.desc()))
    agent_online = bool(agent and agent.last_heartbeat_at and (datetime.now(timezone.utc) - (agent.last_heartbeat_at.replace(tzinfo=timezone.utc) if agent.last_heartbeat_at.tzinfo is None else agent.last_heartbeat_at)).total_seconds() < 45)
    cluster = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.user_id == user.id, KubernetesClusterConnection.selected.is_(True), KubernetesClusterConnection.status == "READY")) if agent_online else None
    cluster_connected = cluster is not None and cluster.agent_id == agent.id
    metadata = cluster.metadata_json if cluster_connected else {}
    deployed_applications = int(metadata.get("orbit_deployment_count", 0)) if isinstance(metadata, dict) else 0
    failed_deployments = int(metadata.get("orbit_failed_deployment_count", 0)) if isinstance(metadata, dict) else 0
    deployed_ids = set(metadata.get("orbit_deployment_repositories", [])) if isinstance(metadata, dict) else set()
    failed_ids = set(metadata.get("orbit_failed_repositories", [])) if isinstance(metadata, dict) else set()
    rows = [_repo_readiness(db, repo, cluster_connected, deployed_ids, failed_ids) for repo in repositories]
    return {"total_repositories": len(rows), "ready_repositories": sum(row["status"] == "Ready to Deploy" for row in rows), "deployed_applications": deployed_applications, "failed_deployments": failed_deployments, "active_local_clusters": int(cluster_connected), "repositories": rows}


@router.get("/deployments/repositories")
def deployment_repositories(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return deployment_overview(db, user)["repositories"]


def _tree_paths(repo: ConnectedRepository) -> list[str]:
    try:
        result = repository_tree(repo.github_connection, repo.owner, repo.name, repo.selected_branch)
        return [item["path"] for item in result.get("tree", []) if item.get("type") == "blob"]
    except HTTPException: raise


@router.get("/deployments/repositories/{repository_id}/compose")
def get_compose(repository_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    paths = [p for p in _tree_paths(repo) if p.rsplit("/", 1)[-1].lower() in COMPOSE_NAMES]
    source = None
    if paths:
        path = sorted(paths, key=lambda p: (p.count("/"), p))[0]
        source = {"path": path, "content": repository_file(repo.github_connection, repo.owner, repo.name, path, repo.selected_branch)}
    draft = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.branch_name == repo.selected_branch, KubernetesConfiguration.source == "COMPOSE_DRAFT").order_by(KubernetesConfiguration.created_at.desc()))
    return {"source": source, "draft": draft.files[0] if draft and draft.files else None, "optional": True}


@router.put("/deployments/repositories/{repository_id}/compose")
def save_compose(repository_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    path, content = payload.get("path", "compose.yaml"), payload.get("content")
    if not isinstance(path, str) or not isinstance(content, str) or len(content) > 500_000: raise HTTPException(422, "A valid Compose path and content are required")
    previous = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.branch_name == repo.selected_branch, KubernetesConfiguration.source == "COMPOSE_DRAFT").order_by(KubernetesConfiguration.version.desc()))
    row = KubernetesConfiguration(user_id=user.id, repository_connection_id=repo.id, branch_name=repo.selected_branch, version=(previous.version + 1 if previous else 1), files=[{"path": path, "content": content}], source="COMPOSE_DRAFT", validation_status="NOT_VALIDATED", validation_result={})
    db.add(row); db.commit(); db.refresh(row)
    return _serialize_config(row)


@router.post("/deployments/repositories/{repository_id}/compose/validate")
def validate_compose(repository_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    get_repository(db, user, repository_id)
    content = payload.get("content")
    if not isinstance(content, str) or len(content) > 500_000: raise HTTPException(422, "Compose content is required and must be under 500 KB")
    try:
        import yaml
        document = yaml.safe_load(content)
        errors = []
        if not isinstance(document, dict): errors.append("Compose document must be a YAML mapping")
        elif not isinstance(document.get("services"), dict) or not document["services"]: errors.append("Compose configuration must define at least one service")
        return {"valid": not errors, "errors": errors, "validation": "YAML structure only; Docker Compose schema validation was not available in the API container"}
    except Exception as exc:
        return {"valid": False, "errors": [str(exc)[:500]], "validation": "YAML parsing"}


@router.get("/kubernetes/repositories/{repository_id}/configurations")
def get_kubernetes_configurations(repository_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    paths = [p for p in _tree_paths(repo) if p.rsplit("/", 1)[-1].lower() in KUBE_NAMES or "/templates/" in f"/{p.lower()}/"]
    source = []
    for path in paths[:40]:
        content = repository_file(repo.github_connection, repo.owner, repo.name, path, repo.selected_branch)
        if content is not None: source.append({"path": path, "content": content})
    configs = db.scalars(select(KubernetesConfiguration).where(KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.branch_name == repo.selected_branch, KubernetesConfiguration.source != "COMPOSE_DRAFT").order_by(KubernetesConfiguration.created_at.desc())).all()
    latest = configs[0] if configs else None
    return {"existing_files": source, "configuration": _serialize_config(latest), "helm_detected": any(p.lower().endswith("/chart.yaml") or p.lower() == "chart.yaml" for p in paths)}


@router.post("/kubernetes/repositories/{repository_id}/configurations")
def import_kubernetes_configuration(repository_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    files = payload.get("files")
    if not isinstance(files, list) or not files or len(files) > 100: raise HTTPException(422, "Select at least one repository Kubernetes file")
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content"), str) or item["path"].startswith("/") or ".." in item["path"].split("/"): raise HTTPException(422, "Each manifest needs a safe relative path and content")
    if sum(len(item["content"]) for item in files) > 5_000_000: raise HTTPException(413, "Combined Kubernetes configuration exceeds 5 MB")
    prior = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.branch_name == repo.selected_branch, KubernetesConfiguration.source != "COMPOSE_DRAFT").order_by(KubernetesConfiguration.version.desc()))
    row = KubernetesConfiguration(user_id=user.id, repository_connection_id=repo.id, branch_name=repo.selected_branch, version=(prior.version + 1 if prior else 1), files=files, source="EXISTING", validation_status="NOT_VALIDATED", validation_result={})
    db.add(row); db.commit(); db.refresh(row)
    return _serialize_config(row)


@router.post("/kubernetes/repositories/{repository_id}/generate")
def generate_kubernetes_configuration(repository_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    readiness = _repo_readiness(db, repo)
    services = readiness["services"]
    if not services or any(not service["image"] for service in services): raise HTTPException(409, "Build a Docker image for every detected service before generating Kubernetes configuration")
    files = []
    for service in services:
        if not service["port"]: raise HTTPException(409, f"Confirm the container port for service '{service['name']}' before generating its Kubernetes configuration")
        name = "".join(c.lower() if c.isalnum() else "-" for c in service["name"]).strip("-")[:50] or f"service-{service['id']}"
        files.extend([
            {"path": f"kubernetes/{name}-deployment.yaml", "content": f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\n  labels:\n    app: {name}\n    app.kubernetes.io/managed-by: orbit\n    orbit.repository-id: '{repository_id}'\nspec:\n  replicas: 1\n  selector:\n    matchLabels:\n      app: {name}\n  template:\n    metadata:\n      labels:\n        app: {name}\n        app.kubernetes.io/managed-by: orbit\n        orbit.repository-id: '{repository_id}'\n    spec:\n      containers:\n        - name: {name}\n          image: {service['image']}\n          imagePullPolicy: IfNotPresent\n          ports:\n            - name: http\n              containerPort: {service['port']}\n"},
            {"path": f"kubernetes/{name}-service.yaml", "content": f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {name}\nspec:\n  selector:\n    app: {name}\n  ports:\n    - name: http\n      port: {service['port']}\n      targetPort: http\n  type: ClusterIP\n"},
        ])
    db.add(KubernetesConfiguration(user_id=user.id, repository_connection_id=repo.id, branch_name=repo.selected_branch, version=1, files=files, source="GENERATED", validation_status="NOT_VALIDATED", validation_result={}))
    db.commit()
    return get_kubernetes_configurations(repository_id, db, user)


@router.put("/kubernetes/configurations/{configuration_id}")
def save_kubernetes_configuration(configuration_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    current = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.id == configuration_id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.source != "COMPOSE_DRAFT"))
    if current is None: raise HTTPException(404, "Kubernetes configuration was not found")
    files = payload.get("files")
    if not isinstance(files, list) or not files or len(files) > 100: raise HTTPException(422, "Configuration must contain between 1 and 100 files")
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content"), str) or len(item["content"]) > 500_000: raise HTTPException(422, "Each configuration file needs a path and content under 500 KB")
        if item["path"].startswith("/") or ".." in item["path"].split("/"): raise HTTPException(422, "Configuration file path must be a safe relative path")
    if sum(len(item["content"]) for item in files) > 5_000_000: raise HTTPException(413, "Combined Kubernetes configuration exceeds 5 MB")
    row = KubernetesConfiguration(user_id=user.id, repository_connection_id=current.repository_connection_id, branch_name=current.branch_name, version=current.version + 1, files=files, source=current.source, validation_status="NOT_VALIDATED", validation_result={})
    db.add(row); db.commit(); db.refresh(row)
    return _serialize_config(row)


@router.post("/kubernetes/configurations/{configuration_id}/validate")
def validate_kubernetes_configuration(configuration_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.id == configuration_id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.source != "COMPOSE_DRAFT"))
    if row is None: raise HTTPException(404, "Kubernetes configuration was not found")
    errors = []
    try:
        import yaml
        for file in row.files:
            docs = list(yaml.safe_load_all(file["content"]))
            if not docs: errors.append({"file": file["path"], "message": "File contains no Kubernetes resources"})
            for doc in docs:
                if doc is None: continue
                if not isinstance(doc, dict) or not doc.get("apiVersion") or not doc.get("kind") or not (doc.get("metadata") or {}).get("name"):
                    errors.append({"file": file["path"], "message": "Each resource needs apiVersion, kind, and metadata.name"})
    except ImportError:
        raise HTTPException(503, "YAML validation is unavailable; install the backend requirements")
    except Exception as exc:
        errors.append({"file": "unknown", "message": str(exc)[:500]})
    row.validation_status = "FAILED" if errors else "PASSED"
    row.validation_result = {"errors": errors, "warnings": [], "schema_validation": "not_performed", "validated_at": datetime.now(timezone.utc).isoformat()}
    row.approved_at = None
    db.commit(); db.refresh(row)
    return _serialize_config(row)


@router.post("/kubernetes/configurations/{configuration_id}/approve")
def approve_kubernetes_configuration(configuration_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.id == configuration_id, KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.source != "COMPOSE_DRAFT"))
    if row is None: raise HTTPException(404, "Kubernetes configuration was not found")
    if row.validation_status != "PASSED": raise HTTPException(409, "Validate Kubernetes configuration successfully before approval")
    row.approved_at = datetime.now(timezone.utc); db.commit(); db.refresh(row)
    return _serialize_config(row)




