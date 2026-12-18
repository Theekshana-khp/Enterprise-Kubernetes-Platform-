from __future__ import annotations

from typing import Any

from .kubernetes import AgentOperationError, deploy, pod_logs, scale_deployment, workloads


def execute(task: dict[str, Any]) -> dict[str, Any]:
    task_type = task.get("type")
    payload = task.get("payload")
    if not isinstance(payload, dict):
        raise AgentOperationError("Task payload must be an object")
    if task_type == "CLUSTER_SNAPSHOT":
        from .kubernetes import detect_clusters
        return {"clusters": detect_clusters()}
    if task_type == "LIST_WORKLOADS":
        return workloads(payload.get("context"))
    if task_type == "DEPLOY":
        return deploy(payload)
    if task_type == "GET_POD_LOGS":
        return pod_logs(payload.get("context"), payload.get("namespace"), payload.get("pod_name"), payload.get("tail_lines", 500))
    if task_type == "SCALE_DEPLOYMENT":
        return scale_deployment(payload.get("context"), payload.get("namespace"), payload.get("deployment_name"), payload.get("replicas"), payload.get("confirmed") is True)
    raise AgentOperationError("Unsupported ORBIT task type")
