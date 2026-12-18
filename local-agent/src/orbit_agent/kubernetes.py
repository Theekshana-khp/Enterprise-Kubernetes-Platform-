from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import yaml


class AgentOperationError(RuntimeError):
    pass


_ALLOWED_KINDS = {"Deployment", "Service", "ConfigMap", "Secret", "Ingress", "PersistentVolumeClaim", "HorizontalPodAutoscaler", "NetworkPolicy"}
_SAFE_NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
_SAFE_NAMESPACE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


def run_fixed(command: list[str], *, input_text: str | None = None, timeout: int = 30) -> str:
    """Run only a fixed executable and argument vector. No shell is involved."""
    if not command or command[0] not in {"kubectl", "minikube", "kind"}:
        raise AgentOperationError("Unsupported local executable")
    executable = shutil.which(command[0])
    if executable is None:
        raise AgentOperationError(f"Required tool '{command[0]}' is not installed or not on PATH")
    try:
        completed = subprocess.run([executable, *command[1:]], input=input_text, capture_output=True, text=True, timeout=timeout, check=False, shell=False)
    except subprocess.TimeoutExpired as exc:
        raise AgentOperationError(f"{command[0]} operation timed out") from exc
    if completed.returncode:
        details = completed.stderr.strip() or completed.stdout.strip() or f"{command[0]} exited with {completed.returncode}"
        raise AgentOperationError(details[-6000:])
    return completed.stdout


def _kubectl(context: str, args: list[str], *, input_text: str | None = None, timeout: int = 30) -> str:
    if not isinstance(context, str) or not context or len(context) > 255:
        raise AgentOperationError("Invalid Kubernetes context")
    return run_fixed(["kubectl", f"--context={context}", *args], input_text=input_text, timeout=timeout)


def detect_clusters() -> list[dict[str, Any]]:
    try:
        contexts = [item.strip() for item in run_fixed(["kubectl", "config", "get-contexts", "-o", "name"]).splitlines() if item.strip()]
    except AgentOperationError:
        return []
    found: list[dict[str, Any]] = []
    for context in contexts:
        kind = "Minikube" if "minikube" in context.lower() else "Kind" if context.lower().startswith("kind-") else "Kubernetes"
        cluster_name = context.removeprefix("kind-") if kind == "Kind" else context
        required_tool = "minikube" if kind == "Minikube" else "kind" if kind == "Kind" else None
        if required_tool and shutil.which(required_tool) is None:
            found.append({"context": context, "cluster_name": cluster_name, "type": kind, "status": "NOT_READY", "metadata": {"nodes": [], "error": f"{required_tool} is not installed on the agent host"}})
            continue
        try:
            version_info = json.loads(_kubectl(context, ["version", "-o", "json"], timeout=15))
            node_data = json.loads(_kubectl(context, ["get", "nodes", "-o", "json"], timeout=20))
            nodes = []
            for node in node_data.get("items", []):
                conditions = node.get("status", {}).get("conditions", [])
                ready = next((condition.get("status") == "True" for condition in conditions if condition.get("type") == "Ready"), False)
                nodes.append({"name": node.get("metadata", {}).get("name", "unknown"), "status": "Ready" if ready else "NotReady", "version": node.get("status", {}).get("nodeInfo", {}).get("kubeletVersion")})
            namespaces = json.loads(_kubectl(context, ["get", "namespaces", "-o", "json"], timeout=20)).get("items", [])
            deployments = json.loads(_kubectl(context, ["get", "deployments", "-A", "-l", "app.kubernetes.io/managed-by=orbit", "-o", "json"], timeout=20)).get("items", [])
            failed = sum(any(c.get("type") == "Progressing" and c.get("status") == "False" or c.get("type") == "ReplicaFailure" and c.get("status") == "True" for c in item.get("status", {}).get("conditions", [])) for item in deployments)
            deployed_repositories = set()
            failed_repositories = set()
            for deployment in deployments:
                repository_id = deployment.get("metadata", {}).get("labels", {}).get("orbit.repository-id")
                conditions = deployment.get("status", {}).get("conditions", [])
                is_failed = any((item.get("type") == "Progressing" and item.get("status") == "False") or (item.get("type") == "ReplicaFailure" and item.get("status") == "True") for item in conditions)
                desired = deployment.get("spec", {}).get("replicas", 1)
                is_ready = deployment.get("status", {}).get("availableReplicas", 0) >= desired
                if repository_id and is_ready and not is_failed: deployed_repositories.add(str(repository_id))
                if repository_id and is_failed: failed_repositories.add(str(repository_id))
            found.append({"context": context, "cluster_name": cluster_name, "type": kind, "status": "READY" if nodes and all(node["status"] == "Ready" for node in nodes) else "NOT_READY", "metadata": {"version": version_info.get("serverVersion", {}).get("gitVersion"), "nodes": nodes, "node_count": len(nodes), "namespace_count": len(namespaces), "orbit_deployment_count": len(deployed_repositories), "orbit_failed_deployment_count": len(failed_repositories), "orbit_deployment_repositories": sorted(deployed_repositories), "orbit_failed_repositories": sorted(failed_repositories)}})
        except (AgentOperationError, json.JSONDecodeError):
            found.append({"context": context, "cluster_name": cluster_name, "type": kind, "status": "NOT_READY", "metadata": {"nodes": [], "error": "Cluster context could not be queried"}})
    return found


def workloads(context: str) -> dict[str, Any]:
    result: dict[str, Any] = {"context": context}
    for key, args in (("namespaces", ["get", "namespaces", "-o", "json"]), ("deployments", ["get", "deployments", "-A", "-o", "json"]), ("pods", ["get", "pods", "-A", "-o", "json"]), ("services", ["get", "services", "-A", "-o", "json"])):
        result[key] = json.loads(_kubectl(context, args, timeout=30)).get("items", [])
    return result


def _validated_documents(files: list[dict[str, str]], namespace: str, repository_id: int) -> str:
    if not _SAFE_NAMESPACE.fullmatch(namespace) or len(namespace) > 63:
        raise AgentOperationError("Invalid target namespace")
    if not isinstance(files, list) or not files or len(files) > 100:
        raise AgentOperationError("Deployment task must contain between 1 and 100 manifest files")
    if sum(len(str(item.get("content", ""))) for item in files if isinstance(item, dict)) > 5_000_000:
        raise AgentOperationError("Combined Kubernetes configuration exceeds 5 MB")
    documents: list[dict[str, Any]] = []
    for file in files:
        if not isinstance(file, dict) or not isinstance(file.get("path"), str) or not isinstance(file.get("content"), str) or len(file["content"]) > 500_000:
            raise AgentOperationError("Manifest file shape or size is invalid")
        if file["path"].startswith("/") or ".." in file["path"].split("/"):
            raise AgentOperationError("Manifest path must be relative and cannot traverse directories")
        for document in yaml.safe_load_all(file["content"]):
            if document is None:
                continue
            if not isinstance(document, dict) or not document.get("apiVersion") or not document.get("kind"):
                raise AgentOperationError(f"Manifest {file['path']} requires apiVersion and kind")
            kind = document["kind"]
            if kind not in _ALLOWED_KINDS:
                raise AgentOperationError(f"Kubernetes kind '{kind}' is not allowed for ORBIT deployment")
            metadata = document.get("metadata")
            if not isinstance(metadata, dict) or not isinstance(metadata.get("name"), str) or not _SAFE_NAME.fullmatch(metadata["name"]):
                raise AgentOperationError(f"Manifest {file['path']} has invalid metadata.name")
            declared_namespace = metadata.get("namespace")
            if declared_namespace and declared_namespace != namespace:
                raise AgentOperationError(f"Manifest {file['path']} targets namespace '{declared_namespace}', expected '{namespace}'")
            metadata["namespace"] = namespace
            if document.get("kind") == "Deployment":
                labels = metadata.get("labels") or {}
                labels["app.kubernetes.io/managed-by"] = "orbit"
                labels["orbit.repository-id"] = str(repository_id)
                document["metadata"]["labels"] = labels
            documents.append(document)
    if not documents:
        raise AgentOperationError("No Kubernetes resources were found in the configuration")
    return "\n---\n".join(yaml.safe_dump(document, sort_keys=False) for document in documents)


def _ensure_images(images: list[str], context: str, cluster_type: str, cluster_name: str) -> list[str]:
    if not isinstance(images, list) or not images or len(images) > 100:
        raise AgentOperationError("Required image references are missing or invalid")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", cluster_name):
        raise AgentOperationError("Cluster name is not valid for local image loading")
    try:
        import docker
        client = docker.from_env(timeout=10)
    except Exception as exc:
        raise AgentOperationError(f"Host Docker image store is unavailable: {exc}") from exc
    loaded = []
    for image in images:
        if not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,511}", image):
            raise AgentOperationError("Invalid container image reference")
        try:
            client.images.get(image)
        except Exception as exc:
            raise AgentOperationError(f"Required host Docker image '{image}' is not available: {exc}") from exc
        if cluster_type == "Minikube":
            run_fixed(["minikube", "image", "load", image, "--profile", cluster_name], timeout=180)
        elif cluster_type == "Kind":
            run_fixed(["kind", "load", "docker-image", image, "--name", cluster_name], timeout=180)
        else:
            raise AgentOperationError("Image loading is supported only for detected Minikube and Kind clusters")
        loaded.append(image)
    client.close()
    # Confirm that the context remained queryable after the image transfer.
    _kubectl(context, ["get", "nodes", "-o", "name"], timeout=30)
    return loaded


def deploy(payload: dict[str, Any]) -> dict[str, Any]:
    context = payload.get("context")
    namespace = payload.get("namespace", "default")
    known = {item["context"]: item for item in detect_clusters()}
    if context not in known or known[context]["status"] != "READY":
        raise AgentOperationError("The requested cluster context is not currently ready on this host")
    cluster = known[context]
    if cluster["type"] not in {"Minikube", "Kind"}:
        raise AgentOperationError("Local deployment supports Minikube and Kind contexts only")
    _kubectl(context, ["get", "namespace", namespace, "-o", "name"], timeout=20)
    repository_id = payload.get("repository_id")
    if type(repository_id) is not int or repository_id <= 0:
        raise AgentOperationError("Deployment task has an invalid repository identifier")
    manifest = _validated_documents(payload.get("files", []), namespace, repository_id)
    documents = list(yaml.safe_load_all(manifest))
    manifest_images = set()
    for doc in documents:
        spec = doc.get("spec", {})
        pod_spec = spec.get("template", {}).get("spec", {}) if isinstance(spec, dict) else {}
        container_spec = pod_spec if pod_spec else spec if doc.get("kind") == "Pod" else {}
        manifest_images.update(container.get("image") for container in container_spec.get("containers", []) + container_spec.get("initContainers", []) if container.get("image"))
    required_images = payload.get("required_images", [])
    if not manifest_images or manifest_images != set(required_images):
        raise AgentOperationError("Task image allowlist does not match images referenced by the approved manifests")
    for doc in documents:
        spec = doc.get("spec", {})
        pod_spec = spec.get("template", {}).get("spec", {}) if isinstance(spec, dict) else {}
        container_spec = pod_spec if pod_spec else spec if doc.get("kind") == "Pod" else {}
        for container in container_spec.get("containers", []) + container_spec.get("initContainers", []):
            if container.get("image") in manifest_images:
                container["imagePullPolicy"] = "IfNotPresent"
    manifest = "\n---\n".join(yaml.safe_dump(document, sort_keys=False) for document in documents)
    loaded = _ensure_images(required_images, context, cluster["type"], cluster["cluster_name"])
    dry_run_output = _kubectl(context, ["apply", "--dry-run=server", "--namespace", namespace, "-f", "-"], input_text=manifest, timeout=60)
    apply_output = _kubectl(context, ["apply", "--namespace", namespace, "-f", "-"], input_text=manifest, timeout=60)
    rollouts: list[dict[str, str]] = []
    for doc in documents:
        if doc.get("kind") == "Deployment":
            name = doc["metadata"]["name"]
            output = _kubectl(context, ["rollout", "status", f"deployment/{name}", "--namespace", namespace, "--timeout=180s"], timeout=190)
            rollouts.append({"name": name, "status": "SUCCEEDED", "output": output[-4000:]})
    deployed = workloads(context)
    return {"context": context, "namespace": namespace, "loaded_images": loaded, "dry_run_output": dry_run_output[-6000:], "apply_output": apply_output[-12000:], "rollouts": rollouts, "workloads": {"deployments": [item for item in deployed["deployments"] if item.get("metadata", {}).get("namespace") == namespace], "pods": [item for item in deployed["pods"] if item.get("metadata", {}).get("namespace") == namespace], "services": [item for item in deployed["services"] if item.get("metadata", {}).get("namespace") == namespace]}}


def pod_logs(context: str, namespace: str, pod_name: str, tail_lines: int = 500) -> dict[str, str]:
    if not _SAFE_NAMESPACE.fullmatch(namespace) or not _SAFE_NAME.fullmatch(pod_name):
        raise AgentOperationError("Invalid namespace or Pod name")
    tail_lines = max(1, min(int(tail_lines), 2000))
    output = _kubectl(context, ["logs", pod_name, "--namespace", namespace, f"--tail={tail_lines}", "--all-containers=true"], timeout=30)
    return {"namespace": namespace, "pod_name": pod_name, "logs": output[-500_000:]}


def scale_deployment(context: str, namespace: str, name: str, replicas: int, confirmed: bool) -> dict[str, Any]:
    if not confirmed:
        raise AgentOperationError("Scaling requires explicit confirmation")
    if not _SAFE_NAMESPACE.fullmatch(namespace) or not _SAFE_NAME.fullmatch(name) or type(replicas) is not int or replicas < 0 or replicas > 100:
        raise AgentOperationError("Invalid namespace, Deployment name, or replica count")
    item = json.loads(_kubectl(context, ["get", "deployment", name, "--namespace", namespace, "-o", "json"], timeout=20))
    if item.get("metadata", {}).get("labels", {}).get("app.kubernetes.io/managed-by") != "orbit":
        raise AgentOperationError("Only Deployments labelled as ORBIT-managed can be scaled")
    output = _kubectl(context, ["scale", f"deployment/{name}", f"--replicas={replicas}", "--namespace", namespace], timeout=30)
    return {"namespace": namespace, "deployment": name, "replicas": replicas, "output": output}
