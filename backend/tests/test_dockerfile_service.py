import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from app.services.dockerfile_service import find_dockerfiles, generate_dockerfile, is_dockerfile_path, validate_dockerfile


def test_detects_root_nested_and_suffixed_dockerfiles():
    tree = {"tree": [
        {"path": "Dockerfile", "type": "blob"},
        {"path": "frontend/Dockerfile.prod", "type": "blob"},
        {"path": "services/api/Dockerfile.dev", "type": "blob"},
        {"path": "README.md", "type": "blob"},
        {"path": "notDockerfile", "type": "blob"},
    ]}
    assert [item["path"] for item in find_dockerfiles(tree)] == ["Dockerfile", "frontend/Dockerfile.prod", "services/api/Dockerfile.dev"]
    assert is_dockerfile_path("src/Dockerfile.production")
    assert not is_dockerfile_path("src/myDockerfile")
    assert find_dockerfiles({"tree": []}) == []


def test_generates_python_template_from_manifest_and_entrypoint():
    content, missing = generate_dockerfile(
        service_name="api", service_path=".", language="Python", framework="FastAPI",
        files={"requirements.txt": "fastapi\nuvicorn\n", "main.py": "from fastapi import FastAPI\napp = FastAPI()\n"},
    )
    assert missing is None
    assert "FROM python:3.12-slim" in content
    assert 'CMD ["uvicorn", "main:app", "--host", "0.0.0.0"]' in content
    assert "USER appuser" in content


def test_generation_requests_confirmation_when_startup_is_ambiguous():
    content, missing = generate_dockerfile(
        service_name="api", service_path=".", language="Python", framework="Flask",
        files={"requirements.txt": "flask\n", "app.py": "from flask import Flask\napp = Flask(__name__)\n"},
    )
    assert content is None
    assert "confirm the production WSGI startup command" in missing


def test_go_template_uses_detected_nested_entry_point():
    content, missing = generate_dockerfile(
        service_name="worker", service_path="services/worker", language="Go", framework=None,
        files={"services/worker/go.mod": "module example/worker\ngo 1.22\n", "services/worker/cmd/worker/main.go": "package main\nfunc main() {}\n"},
    )
    assert missing is None
    assert "go build -o /out/app ./cmd/worker" in content


def test_static_validation_reports_copy_errors_and_warnings():
    result = validate_dockerfile("FROM python:latest\nCOPY missing.txt .\n", {"requirements.txt"})
    assert result["status"] == "FAILED"
    assert any("missing.txt" in message for message in result["errors"])
    assert any(":latest" in message for message in result["warnings"])
    assert result["build_performed"] is False


def test_static_validation_passes_valid_minimal_file():
    result = validate_dockerfile("FROM python:3.12-slim\nUSER 10001\nCMD [\"python\", \"main.py\"]\n", {"main.py"})
    assert result["status"] == "PASSED"
    assert not result["errors"]
    assert not result["warnings"]


def test_validation_handles_multiline_instructions():
    result = validate_dockerfile("FROM python:3.12-slim\nENV PYTHONDONTWRITEBYTECODE=1 \\\n PYTHONUNBUFFERED=1\nUSER 10001\nCMD [\"python\", \"main.py\"]\n", {"main.py"})
    assert result["status"] == "PASSED"
