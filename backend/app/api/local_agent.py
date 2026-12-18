from __future__ import annotations

import hashlib
import json
import secrets
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.api.repositories import get_repository
from app.database.connection import get_db
from app.models.deployment import AgentConnection, AgentPairing, AgentTask, AgentTaskResult, KubernetesClusterConnection, KubernetesConfiguration, LocalAgent
from app.models.docker_build import DockerBuildJob
from app.models.dockerfile import DockerfileConfiguration
from app.models.repository_analysis import RepositoryAnalysis
from app.models.user import User
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/local-agent", tags=["Local Kubernetes Agent"])
TASK_TYPES = {"CLUSTER_SNAPSHOT", "LIST_WORKLOADS", "DEPLOY", "GET_POD_LOGS", "SCALE_DEPLOYMENT"}
HEARTBEAT_TTL_SECONDS = 45
AGENT_TOKEN_TTL = timedelta(days=30)
TOKEN_ROTATION_GRACE = timedelta(minutes=10)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _agent_token(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> LocalAgent:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Agent bearer credential is required")
    token = authorization[7:].strip()
    if len(token) < 32 or len(token) > 256: raise HTTPException(401, "Agent credential is invalid or revoked")
    digest = _digest(token)
    now = datetime.now(timezone.utc)
    agent = db.scalar(select(LocalAgent).where(or_(LocalAgent.token_hash == digest, and_(LocalAgent.previous_token_hash == digest, LocalAgent.previous_token_expires_at > now)), LocalAgent.status != "REVOKED", LocalAgent.revoked_at.is_(None)))
    if agent is None:
        raise HTTPException(401, "Agent credential is invalid or revoked")
    if agent.token_hash == digest and (agent.token_expires_at is None or _utc(agent.token_expires_at) <= now):
        raise HTTPException(401, "Agent credential has expired; pair the agent again")
    return agent


def _is_online(agent: LocalAgent) -> bool:
    return agent.status == "CONNECTED" and agent.approved and agent.last_heartbeat_at is not None and (datetime.now(timezone.utc) - _utc(agent.last_heartbeat_at)).total_seconds() < HEARTBEAT_TTL_SECONDS


def _agent_json(agent: LocalAgent) -> dict[str, Any]:
    state = "CONNECTED" if _is_online(agent) else "PENDING_APPROVAL" if agent.status == "PENDING" else "DISCONNECTED"
    return {"id": agent.id, "name": agent.name, "status": state, "approved": agent.approved, "agent_version": agent.agent_version, "platform": agent.platform, "capabilities": agent.capabilities, "created_at": agent.created_at, "last_heartbeat_at": agent.last_heartbeat_at, "token_expires_at": agent.token_expires_at}


@router.post("/pairings")
def create_pairing(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    code = secrets.token_urlsafe(24)
    db.add(AgentPairing(user_id=user.id, code_hash=_digest(code), expires_at=now + timedelta(minutes=5)))
    db.commit()
    return {"pairing_code": code, "expires_at": now + timedelta(minutes=5), "single_use": True}


@router.post("/register")
def register_agent(payload: dict, db: Session = Depends(get_db)):
    code, name = payload.get("pairing_code"), payload.get("name", "ORBIT Local Agent")
    if not isinstance(code, str) or not isinstance(name, str) or not name.strip() or len(name) > 255:
        raise HTTPException(422, "A valid pairing code and agent name are required")
    pairing = db.scalar(select(AgentPairing).where(AgentPairing.code_hash == _digest(code)).with_for_update())
    now = datetime.now(timezone.utc)
    if pairing is None or pairing.used_at is not None or _utc(pairing.expires_at) <= now:
        raise HTTPException(401, "Pairing code is invalid, expired, or already used")
    pairing.used_at = now
    token = secrets.token_urlsafe(48)
    expires = now + AGENT_TOKEN_TTL
    agent = LocalAgent(user_id=pairing.user_id, name=name.strip(), token_hash=_digest(token), status="PENDING", approved=False, capabilities=[], token_expires_at=expires)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return {"agent_id": agent.id, "agent_token": token, "expires_at": expires, "approved": False, "message": "Approve this agent in ORBIT before it can receive tasks."}


@router.post("/agent/credential/rotate")
def rotate_agent_credential(db: Session = Depends(get_db), agent: LocalAgent = Depends(_agent_token)):
    now = datetime.now(timezone.utc)
    token = secrets.token_urlsafe(48)
    agent.previous_token_hash = agent.token_hash
    agent.previous_token_expires_at = now + TOKEN_ROTATION_GRACE
    agent.token_hash = _digest(token)
    agent.token_expires_at = now + AGENT_TOKEN_TTL
    db.commit()
    return {"agent_token": token, "expires_at": agent.token_expires_at}


@router.get("/agents")
def list_agents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agents = db.scalars(select(LocalAgent).where(LocalAgent.user_id == user.id, LocalAgent.status != "REVOKED").order_by(LocalAgent.created_at.desc())).all()
    changed = False
    for agent in agents:
        if agent.status == "CONNECTED" and not _is_online(agent):
            agent.status = "DISCONNECTED"
            _end_agent_connections(db, agent.id)
            changed = True
    if changed: db.commit()
    return [_agent_json(agent) for agent in agents]


@router.post("/agents/{agent_id}/approve")
def approve_agent(agent_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = db.scalar(select(LocalAgent).where(LocalAgent.id == agent_id, LocalAgent.user_id == user.id, LocalAgent.status != "REVOKED"))
    if agent is None: raise HTTPException(404, "Agent was not found")
    agent.approved = True
    agent.status = "DISCONNECTED"
    db.commit(); db.refresh(agent)
    return _agent_json(agent)


@router.post("/agents/{agent_id}/revoke")
def revoke_agent(agent_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = db.scalar(select(LocalAgent).where(LocalAgent.id == agent_id, LocalAgent.user_id == user.id))
    if agent is None: raise HTTPException(404, "Agent was not found")
    agent.status = "REVOKED"; agent.approved = False; agent.revoked_at = datetime.now(timezone.utc)
    _end_agent_connections(db, agent.id)
    db.query(KubernetesClusterConnection).filter(KubernetesClusterConnection.agent_id == agent.id).update({"selected": False, "status": "DISCONNECTED"})
    cancelled = _cancel_queued_tasks(db, agent.id)
    running = db.scalar(select(AgentTask.id).where(AgentTask.agent_id == agent.id, AgentTask.status == "RUNNING").limit(1))
    db.commit()
    return {"revoked": True, "agent_id": agent.id, "queued_tasks_cancelled": cancelled, "task_in_progress": running is not None}


@router.post("/agents/{agent_id}/disconnect")
def disconnect_agent(agent_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = db.scalar(select(LocalAgent).where(LocalAgent.id == agent_id, LocalAgent.user_id == user.id, LocalAgent.status != "REVOKED"))
    if agent is None: raise HTTPException(404, "Agent was not found")
    agent.approved = False; agent.status = "SUSPENDED"
    _end_agent_connections(db, agent.id)
    db.query(KubernetesClusterConnection).filter(KubernetesClusterConnection.agent_id == agent.id).update({"selected": False, "status": "DISCONNECTED"})
    cancelled = _cancel_queued_tasks(db, agent.id)
    running = db.scalar(select(AgentTask.id).where(AgentTask.agent_id == agent.id, AgentTask.status == "RUNNING").limit(1))
    db.commit()
    return {"disconnected": True, "agent_id": agent.id, "queued_tasks_cancelled": cancelled, "task_in_progress": running is not None}


def _end_agent_connections(db: Session, agent_id: int) -> None:
    for connection in db.scalars(select(AgentConnection).where(AgentConnection.agent_id == agent_id, AgentConnection.status == "CONNECTED")).all():
        connection.status = "DISCONNECTED"; connection.disconnected_at = datetime.now(timezone.utc)


def _cancel_queued_tasks(db: Session, agent_id: int) -> int:
    tasks = db.scalars(select(AgentTask).where(AgentTask.agent_id == agent_id, AgentTask.status == "QUEUED")).all()
    for task in tasks:
        task.status = "CANCELLED"; task.finished_at = datetime.now(timezone.utc)
        db.add(AgentTaskResult(task_id=task.id, status="CANCELLED", result={}, logs="Task cancelled when the agent was disconnected or revoked.", error_message="Agent disconnected"))
    return len(tasks)


@router.post("/agent/heartbeat")
def heartbeat(payload: dict, db: Session = Depends(get_db), agent: LocalAgent = Depends(_agent_token)):
    agent.last_heartbeat_at = datetime.now(timezone.utc)
    agent.agent_version = str(payload.get("agent_version", "unknown"))[:50]
    agent.platform = str(payload.get("platform", "unknown"))[:100]
    caps = payload.get("capabilities", [])
    agent.capabilities = [str(item)[:60] for item in caps[:20]] if isinstance(caps, list) else []
    agent.status = "CONNECTED" if agent.approved else "PENDING" if agent.status == "PENDING" else "SUSPENDED"
    connection = db.scalar(select(AgentConnection).where(AgentConnection.agent_id == agent.id, AgentConnection.status == "CONNECTED").order_by(AgentConnection.connected_at.desc()))
    if agent.approved:
        if connection is None:
            connection = AgentConnection(user_id=agent.user_id, agent_id=agent.id, status="CONNECTED", last_seen_at=datetime.now(timezone.utc))
            db.add(connection)
        else:
            connection.last_seen_at = datetime.now(timezone.utc)
    else:
        _end_agent_connections(db, agent.id)
    clusters = payload.get("clusters", [])
    if not isinstance(clusters, list) or len(clusters) > 100: raise HTTPException(422, "Cluster report must be a list of at most 100 entries")
    found_contexts = set()
    for item in clusters:
        if not isinstance(item, dict) or not isinstance(item.get("context"), str): continue
        context = item["context"][:255]
        found_contexts.add(context)
        row = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.agent_id == agent.id, KubernetesClusterConnection.context_name == context))
        values = {"cluster_name": str(item.get("cluster_name", context))[:255], "cluster_type": str(item.get("type", "Kubernetes"))[:30], "status": str(item.get("status", "UNKNOWN"))[:20], "metadata_json": item.get("metadata", {}) if isinstance(item.get("metadata", {}), dict) else {}, "refreshed_at": datetime.now(timezone.utc)}
        if row is None:
            row = KubernetesClusterConnection(user_id=agent.user_id, agent_id=agent.id, context_name=context, selected=False, **values)
            db.add(row)
        else:
            for key, value in values.items(): setattr(row, key, value)
    stale = db.scalars(select(KubernetesClusterConnection).where(KubernetesClusterConnection.agent_id == agent.id)).all()
    for row in stale:
        if row.context_name not in found_contexts: row.status = "NOT_DETECTED"
    db.commit()
    return {"approved": agent.approved, "heartbeat_interval_seconds": 10, "task_poll_interval_seconds": 2}


@router.get("/agent/tasks/next")
def next_task(db: Session = Depends(get_db), agent: LocalAgent = Depends(_agent_token)):
    if not _is_online(agent) or not agent.approved: return {"task": None}
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    stale_tasks = db.scalars(select(AgentTask).where(AgentTask.agent_id == agent.id, AgentTask.status == "RUNNING", AgentTask.started_at < cutoff).with_for_update()).all()
    for stale in stale_tasks:
        stale.status = "FAILED"; stale.finished_at = datetime.now(timezone.utc)
        db.add(AgentTaskResult(task_id=stale.id, status="FAILED", result={}, logs="Agent task timed out without a result.", error_message="Agent task timed out"))
    if stale_tasks: db.commit()
    task = db.scalar(select(AgentTask).where(AgentTask.agent_id == agent.id, AgentTask.status == "QUEUED").order_by(AgentTask.created_at).with_for_update(skip_locked=True))
    if task is None: return {"task": None}
    task.status = "RUNNING"; task.started_at = datetime.now(timezone.utc); db.commit(); db.refresh(task)
    return {"task": {"id": task.id, "type": task.task_type, "payload": task.payload, "created_at": task.created_at}}


@router.post("/agent/tasks/{task_id}/result")
def submit_result(task_id: int, payload: dict, db: Session = Depends(get_db), agent: LocalAgent = Depends(_agent_token)):
    task = db.scalar(select(AgentTask).where(AgentTask.id == task_id, AgentTask.agent_id == agent.id, AgentTask.status == "RUNNING"))
    if task is None: raise HTTPException(404, "Active agent task was not found")
    result_status = payload.get("status")
    result = payload.get("result", {})
    logs = payload.get("logs", "")
    error = payload.get("error")
    if result_status not in {"SUCCEEDED", "FAILED"} or not isinstance(result, dict) or not isinstance(logs, str) or len(logs) > 1_000_000 or len(json.dumps(result, default=str)) > 5_000_000:
        raise HTTPException(422, "Task result must include SUCCEEDED or FAILED, a result object under 5 MB, and logs under 1 MB")
    task.status = result_status; task.finished_at = datetime.now(timezone.utc)
    db.add(AgentTaskResult(task_id=task.id, status=result_status, result=result, logs=logs, error_message=str(error)[:5000] if error else None))
    if task.task_type == "CLUSTER_SNAPSHOT" and result_status == "SUCCEEDED" and isinstance(result.get("clusters"), list):
        seen = set()
        for item in result["clusters"]:
            if not isinstance(item, dict) or not isinstance(item.get("context"), str): continue
            context = item["context"][:255]; seen.add(context)
            cluster = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.agent_id == agent.id, KubernetesClusterConnection.context_name == context))
            values = {"cluster_name": str(item.get("cluster_name", context))[:255], "cluster_type": str(item.get("type", "Kubernetes"))[:30], "status": str(item.get("status", "UNKNOWN"))[:20], "metadata_json": item.get("metadata", {}) if isinstance(item.get("metadata", {}), dict) else {}, "refreshed_at": datetime.now(timezone.utc)}
            if cluster is None: db.add(KubernetesClusterConnection(user_id=agent.user_id, agent_id=agent.id, context_name=context, selected=False, **values))
            else:
                for key, value in values.items(): setattr(cluster, key, value)
        for stale in db.scalars(select(KubernetesClusterConnection).where(KubernetesClusterConnection.agent_id == agent.id)).all():
            if stale.context_name not in seen: stale.status = "NOT_DETECTED"
    db.commit()
    return {"accepted": True}


def _agent_by_id(db: Session, user: User, agent_id: int | None = None) -> LocalAgent:
    query = select(LocalAgent).where(LocalAgent.user_id == user.id, LocalAgent.approved.is_(True), LocalAgent.status != "REVOKED")
    if agent_id: query = query.where(LocalAgent.id == agent_id)
    else: query = query.order_by(LocalAgent.last_heartbeat_at.desc())
    agent = db.scalar(query)
    if agent is None or not _is_online(agent): raise HTTPException(409, "Approve and connect a local ORBIT agent before continuing")
    return agent


@router.get("/clusters")
def clusters(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agents = db.scalars(select(LocalAgent).where(LocalAgent.user_id == user.id, LocalAgent.approved.is_(True), LocalAgent.status != "REVOKED")).all()
    online_ids = [item.id for item in agents if _is_online(item)]
    if not online_ids: return {"agent_connected": False, "clusters": []}
    rows = db.scalars(select(KubernetesClusterConnection).where(KubernetesClusterConnection.user_id == user.id, KubernetesClusterConnection.agent_id.in_(online_ids)).order_by(KubernetesClusterConnection.cluster_name)).all()
    return {"agent_connected": True, "clusters": [{"id": row.id, "agent_id": row.agent_id, "context": row.context_name, "cluster_name": row.cluster_name, "type": row.cluster_type, "status": row.status, "selected": row.selected, "metadata": row.metadata_json, "refreshed_at": row.refreshed_at} for row in rows]}


@router.post("/clusters/{cluster_id}/select")
def select_cluster(cluster_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.id == cluster_id, KubernetesClusterConnection.user_id == user.id))
    if row is None: raise HTTPException(404, "Cluster context was not found")
    if row.cluster_type not in {"Minikube", "Kind"}: raise HTTPException(409, "Local deployment supports Minikube and Kind contexts only")
    agent = _agent_by_id(db, user, row.agent_id)
    if row.status != "READY": raise HTTPException(409, "Cluster is not ready")
    db.query(KubernetesClusterConnection).filter(KubernetesClusterConnection.user_id == user.id).update({"selected": False})
    row.selected = True; row.connected_at = datetime.now(timezone.utc); db.commit()
    task = _queue_task(db, user, agent, "CLUSTER_SNAPSHOT", {"context": row.context_name})
    return {"cluster_id": row.id, "task_id": task.id, "selected": True}


@router.post("/clusters/refresh")
def refresh_clusters(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = _agent_by_id(db, user)
    task = _queue_task(db, user, agent, "CLUSTER_SNAPSHOT", {})
    return {"task_id": task.id, "status": task.status}


@router.post("/clusters/disconnect")
def disconnect_cluster(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.query(KubernetesClusterConnection).filter(KubernetesClusterConnection.user_id == user.id).update({"selected": False, "status": "DISCONNECTED"})
    db.commit()
    return {"disconnected": True}


def _queue_task(db: Session, user: User, agent: LocalAgent, task_type: str, payload: dict) -> AgentTask:
    if task_type not in TASK_TYPES: raise HTTPException(422, "Unsupported agent task")
    task = AgentTask(user_id=user.id, agent_id=agent.id, task_type=task_type, status="QUEUED", payload=payload)
    db.add(task); db.commit(); db.refresh(task)
    return task


def _selected_cluster_and_agent(db: Session, user: User) -> tuple[KubernetesClusterConnection, LocalAgent]:
    cluster = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.user_id == user.id, KubernetesClusterConnection.selected.is_(True), KubernetesClusterConnection.status == "READY"))
    if cluster is None: raise HTTPException(409, "Select a ready local cluster first")
    return cluster, _agent_by_id(db, user, cluster.agent_id)


@router.post("/workloads/refresh")
def refresh_workloads(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cluster, agent = _selected_cluster_and_agent(db, user)
    task = _queue_task(db, user, agent, "LIST_WORKLOADS", {"context": cluster.context_name})
    return {"task_id": task.id}


@router.get("/tasks/{task_id}")
def get_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = db.scalar(select(AgentTask).where(AgentTask.id == task_id, AgentTask.user_id == user.id))
    if task is None: raise HTTPException(404, "Task was not found")
    result = db.scalar(select(AgentTaskResult).where(AgentTaskResult.task_id == task.id))
    return {"id": task.id, "type": task.task_type, "status": task.status, "result": result.result if result else None, "logs": result.logs if result else "", "error": result.error_message if result else None, "created_at": task.created_at, "finished_at": task.finished_at}


@router.post("/workloads/pods/{namespace}/{pod_name}/logs")
def pod_logs(namespace: str, pod_name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cluster, agent = _selected_cluster_and_agent(db, user)
    task = _queue_task(db, user, agent, "GET_POD_LOGS", {"context": cluster.context_name, "namespace": namespace, "pod_name": pod_name, "tail_lines": 500})
    return {"task_id": task.id}


@router.post("/workloads/deployments/{namespace}/{deployment_name}/scale")
def scale_deployment(namespace: str, deployment_name: str, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    replicas = payload.get("replicas")
    if type(replicas) is not int or replicas < 0 or replicas > 100 or payload.get("confirmed") is not True: raise HTTPException(422, "Choose 0-100 replicas and explicitly confirm scaling")
    cluster, agent = _selected_cluster_and_agent(db, user)
    task = _queue_task(db, user, agent, "SCALE_DEPLOYMENT", {"context": cluster.context_name, "namespace": namespace, "deployment_name": deployment_name, "replicas": replicas, "confirmed": True})
    return {"task_id": task.id}


@router.post("/deployments/repositories/{repository_id}/deploy")
def deploy_repository(repository_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    repo = get_repository(db, user, repository_id)
    agent = _agent_by_id(db, user)
    cluster = db.scalar(select(KubernetesClusterConnection).where(KubernetesClusterConnection.user_id == user.id, KubernetesClusterConnection.agent_id == agent.id, KubernetesClusterConnection.selected.is_(True), KubernetesClusterConnection.status == "READY"))
    if cluster is None: raise HTTPException(409, "Select a ready cluster connected to this agent")
    namespace = payload.get("namespace", "default")
    if not isinstance(namespace, str) or len(namespace) > 63 or not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", namespace): raise HTTPException(422, "A valid Kubernetes namespace is required")
    config = db.scalar(select(KubernetesConfiguration).where(KubernetesConfiguration.id == payload.get("configuration_id"), KubernetesConfiguration.user_id == user.id, KubernetesConfiguration.repository_connection_id == repo.id, KubernetesConfiguration.branch_name == repo.selected_branch, KubernetesConfiguration.approved_at.is_not(None), KubernetesConfiguration.validation_status == "PASSED"))
    if config is None: raise HTTPException(409, "A validated and approved Kubernetes configuration for the selected branch is required")
    analysis = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repo.id, RepositoryAnalysis.status == "completed").order_by(RepositoryAnalysis.created_at.desc()))
    if analysis is None: raise HTTPException(409, "Complete repository analysis before deployment")
    selected_files = list(db.scalars(select(DockerfileConfiguration).where(DockerfileConfiguration.repository_connection_id == repo.id, DockerfileConfiguration.repository_analysis_id == analysis.id, DockerfileConfiguration.status == "APPROVED", DockerfileConfiguration.is_selected.is_(True))).all())
    builds = list(db.scalars(select(DockerBuildJob).where(DockerBuildJob.repository_connection_id == repo.id, DockerBuildJob.user_id == user.id, DockerBuildJob.status == "SUCCEEDED").order_by(DockerBuildJob.finished_at.desc())).all())
    image_by_dockerfile = {}
    for build in builds: image_by_dockerfile.setdefault(build.dockerfile_configuration_id, build.image_tag)
    if not selected_files or any(file.id not in image_by_dockerfile for file in selected_files): raise HTTPException(409, "Build a successful Docker image from every selected approved Dockerfile first")
    allowed_images = set(image_by_dockerfile[file.id] for file in selected_files)
    try:
        import yaml
        referenced_images = set()
        for manifest in config.files:
            for document in yaml.safe_load_all(manifest["content"]):
                if not isinstance(document, dict): continue
                spec = document.get("spec", {})
                pod_spec = spec.get("template", {}).get("spec", {}) if isinstance(spec, dict) else {}
                container_spec = pod_spec if pod_spec else spec if document.get("kind") == "Pod" else {}
                for container in container_spec.get("containers", []) + container_spec.get("initContainers", []):
                    image = container.get("image")
                    if image: referenced_images.add(image)
    except Exception as exc:
        raise HTTPException(409, f"Approved manifest image references could not be read: {exc}")
    if not referenced_images or not referenced_images.issubset(allowed_images): raise HTTPException(409, "Every manifest container image must match a successful image build for this repository")
    images = sorted(referenced_images)
    task = _queue_task(db, user, agent, "DEPLOY", {"repository_id": repo.repository_id, "repository_name": repo.full_name, "branch": repo.selected_branch, "configuration_id": config.id, "configuration_version": config.version, "namespace": namespace, "context": cluster.context_name, "files": config.files, "required_images": images})
    return {"task_id": task.id, "status": task.status}


@router.get("/deployments/history")
def deployment_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tasks = db.scalars(select(AgentTask).where(AgentTask.user_id == user.id, AgentTask.task_type == "DEPLOY").order_by(AgentTask.created_at.desc()).limit(100)).all()
    output = []
    for task in tasks:
        result = db.scalar(select(AgentTaskResult).where(AgentTaskResult.task_id == task.id))
        output.append({"id": task.id, "repository_id": task.payload.get("repository_id"), "repository_name": task.payload.get("repository_name"), "branch": task.payload.get("branch"), "context": task.payload.get("context"), "namespace": task.payload.get("namespace"), "configuration_version": task.payload.get("configuration_version"), "status": task.status, "result": result.result if result else None, "logs": result.logs if result else "", "error": result.error_message if result else None, "created_at": task.created_at, "finished_at": task.finished_at})
    return output
