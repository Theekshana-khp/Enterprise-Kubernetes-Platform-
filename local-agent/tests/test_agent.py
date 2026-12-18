import json

import pytest

from orbit_agent import kubernetes
from orbit_agent.client import validate_backend_url
from orbit_agent.executor import execute
from orbit_agent.kubernetes import AgentOperationError


def test_backend_url_requires_tls_except_localhost():
    assert validate_backend_url("https://orbit.example.test/") == "https://orbit.example.test"
    assert validate_backend_url("http://localhost:8000") == "http://localhost:8000"
    with pytest.raises(ValueError):
        validate_backend_url("http://orbit.example.test")


def test_detect_clusters_reports_minikube_and_kind(monkeypatch):
    monkeypatch.setattr(kubernetes, "run_fixed", lambda argv, **kwargs: "minikube\nkind-dev\n")
    monkeypatch.setattr(kubernetes.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    def fake(context, argv, **kwargs):
        if argv[:2] == ["version", "-o"]:
            return json.dumps({"serverVersion": {"gitVersion": "v1.30.0"}})
        if argv[:3] == ["get", "nodes", "-o"]:
            return json.dumps({"items": [{"metadata": {"name": "node-1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}], "nodeInfo": {"kubeletVersion": "v1.30.0"}}}]})
        if argv[:3] == ["get", "namespaces", "-o"]:
            return json.dumps({"items": [{}]})
        return json.dumps({"items": []})
    monkeypatch.setattr(kubernetes, "_kubectl", fake)
    clusters = kubernetes.detect_clusters()
    assert [cluster["type"] for cluster in clusters] == ["Minikube", "Kind"]
    assert all(cluster["status"] == "READY" for cluster in clusters)
    assert clusters[1]["cluster_name"] == "dev"


def test_manifest_validation_restricts_kind_namespace_and_paths():
    content = "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  template:\n    spec:\n      containers:\n      - name: api\n        image: orbit/api:1\n"
    normalized = kubernetes._validated_documents([{"path": "kubernetes/api.yaml", "content": content}], "apps", 321)
    assert "namespace: apps" in normalized
    assert "orbit.repository-id: '321'" in normalized
    with pytest.raises(AgentOperationError):
        kubernetes._validated_documents([{"path": "../bad.yaml", "content": content}], "apps", 321)
    with pytest.raises(AgentOperationError):
        kubernetes._validated_documents([{"path": "bad.yaml", "content": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: other\n"}], "apps", 321)


def test_executor_rejects_unknown_or_arbitrary_task_types():
    with pytest.raises(AgentOperationError):
        execute({"type": "SHELL", "payload": {"command": "rm -rf /"}})


def test_kind_image_load_uses_fixed_local_tool(monkeypatch):
    calls = []
    class Images:
        def get(self, image): calls.append(("inspect", image)); return object()
    class Docker:
        images = Images()
        def close(self): pass
    import docker
    monkeypatch.setattr(docker, "from_env", lambda **kwargs: Docker())
    monkeypatch.setattr(kubernetes, "run_fixed", lambda argv, **kwargs: calls.append((argv[0], argv[1:])) or "")
    monkeypatch.setattr(kubernetes, "_kubectl", lambda *args, **kwargs: "kind-dev\n")
    loaded = kubernetes._ensure_images(["orbit/api:1"], "kind-dev", "Kind", "dev")
    assert loaded == ["orbit/api:1"]
    assert ("kind", ["load", "docker-image", "orbit/api:1", "--name", "dev"]) in calls
    kubernetes._ensure_images(["orbit/api:1"], "minikube", "Minikube", "minikube")
    assert ("minikube", ["image", "load", "orbit/api:1", "--profile", "minikube"]) in calls


def test_deploy_returns_rollout_and_actual_workloads(monkeypatch):
    monkeypatch.setattr(kubernetes, "detect_clusters", lambda: [{"context": "kind-dev", "cluster_name": "dev", "type": "Kind", "status": "READY"}])
    monkeypatch.setattr(kubernetes, "_ensure_images", lambda images, *args: images)
    calls = []
    def kubectl(context, args, **kwargs):
        calls.append(args)
        if args[:2] == ["get", "namespace"]: return "namespace/apps\n"
        if args[0] == "apply": return "deployment.apps/api configured\n"
        if args[0] == "rollout": return "deployment api successfully rolled out\n"
        kind = args[1]
        return json.dumps({"items": [{"metadata": {"name": "api", "namespace": "apps"}}]})
    monkeypatch.setattr(kubernetes, "_kubectl", kubectl)
    payload = {"context": "kind-dev", "cluster_type": "Kind", "namespace": "apps", "repository_id": 42, "required_images": ["orbit/api:1"], "files": [{"path": "deployment.yaml", "content": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  template:\n    spec:\n      containers:\n      - name: api\n        image: orbit/api:1\n"}]}
    result = kubernetes.deploy(payload)
    assert result["rollouts"][0]["status"] == "SUCCEEDED"
    assert len(result["workloads"]["deployments"]) == 1
    assert any(args[0] == "apply" and "--dry-run=server" in args for args in calls)


def test_deploy_surfaces_failed_rollout(monkeypatch):
    monkeypatch.setattr(kubernetes, "detect_clusters", lambda: [{"context": "minikube", "cluster_name": "minikube", "type": "Minikube", "status": "READY"}])
    monkeypatch.setattr(kubernetes, "_ensure_images", lambda images, *args: images)
    def kubectl(context, args, **kwargs):
        if args[:2] == ["get", "namespace"]: return "namespace/default\n"
        if args[0] == "rollout": raise AgentOperationError("ImagePullBackOff")
        if args[0] == "get" and args[1] == "nodes": return "node/minikube\n"
        return "applied\n"
    monkeypatch.setattr(kubernetes, "_kubectl", kubectl)
    payload = {"context": "minikube", "cluster_type": "Minikube", "namespace": "default", "repository_id": 42, "required_images": ["orbit/api:1"], "files": [{"path": "deployment.yaml", "content": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  template:\n    spec:\n      containers:\n      - name: api\n        image: orbit/api:1\n"}]}
    with pytest.raises(AgentOperationError, match="ImagePullBackOff"):
        kubernetes.deploy(payload)


def test_workload_and_pod_log_queries_return_actual_client_output(monkeypatch):
    def fake(context, args, **kwargs):
        if args[0] == "logs":
            return "api-logs\n"
        if args[1] == "pods":
            return json.dumps({"items": [{"metadata": {"name": "api-123", "namespace": "apps"}, "status": {"phase": "Running"}}]})
        return json.dumps({"items": [{"metadata": {"name": args[1], "namespace": "apps"}}]})
    monkeypatch.setattr(kubernetes, "_kubectl", fake)
    result = kubernetes.workloads("kind-dev")
    assert result["pods"][0]["status"]["phase"] == "Running"
    logs = kubernetes.pod_logs("kind-dev", "apps", "api-123", 100)
    assert logs["logs"] == "api-logs\n"


def test_scale_requires_orbit_management_and_explicit_confirmation(monkeypatch):
    calls = []
    def fake(context, args, **kwargs):
        calls.append(args)
        if args[:2] == ["get", "deployment"]:
            return json.dumps({"metadata": {"labels": {"app.kubernetes.io/managed-by": "orbit"}}})
        return "scaled\n"
    monkeypatch.setattr(kubernetes, "_kubectl", fake)
    result = kubernetes.scale_deployment("apps", "api", "api", 3, True)
    assert result["replicas"] == 3
    assert calls[-1][0] == "scale"
    with pytest.raises(AgentOperationError, match="confirmation"):
        kubernetes.scale_deployment("apps", "api", "api", 2, False)
