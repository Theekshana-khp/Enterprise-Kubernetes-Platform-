import io
import re
import shutil
import stat
import tempfile
import threading
import time
import zipfile
from types import SimpleNamespace
from pathlib import Path, PurePosixPath

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.database.connection import SessionLocal
from app.models.docker_build import DockerBuildJob
from app.models.dockerfile import DockerfileConfiguration
from app.models.github import ConnectedRepository
from app.services.github_service import repository_archive

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_CONTEXT_BYTES = 500 * 1024 * 1024
MAX_ARCHIVE_FILES = 10_000
MAX_LOG_CHARS = 1_000_000
BUILD_TIMEOUT_SECONDS = 20 * 60
_active_builds: dict[int, tuple[threading.Event, object | None]] = {}
_active_builds_lock = threading.Lock()


def cancel_docker_build(job_id: int) -> bool:
    """Request cancellation and close the active Docker response, if available."""
    with _active_builds_lock:
        active = _active_builds.get(job_id)
        if active is None:
            return False
        cancel_event, stream = active
        cancel_event.set()
        # docker-py's build iterator wraps a requests response. Closing it makes
        # the daemon see a disconnected client and releases a blocked log read.
        frame = getattr(stream, "gi_frame", None)
        response = frame.f_locals.get("response") if frame is not None else None
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        return True


def docker_image_tag(repository: ConnectedRepository, dockerfile: DockerfileConfiguration) -> str:
    service = re.sub(r"[^a-z0-9]+", "-", dockerfile.service_name.lower()).strip("-") or "app"
    repository_name = re.sub(r"[^a-z0-9]+", "-", f"{repository.owner}-{repository.name}".lower()).strip("-")
    image_name = f"{repository_name}-{service}"[:200].strip("-") or "application"
    return f"orbit/{image_name}:dockerfile-{dockerfile.id}-v{dockerfile.version}"


def _safe_relative_path(value: str, label: str) -> PurePosixPath:
    path = PurePosixPath(value or ".")
    if path.is_absolute() or any(part in {"..", ""} for part in path.parts) or "\\" in value or "\x00" in value:
        raise ValueError(f"Unsafe {label} path")
    return path


def _extract_archive(payload: bytes, destination: Path) -> Path:
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ValueError("Repository archive exceeds the 100 MB limit")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise ValueError("GitHub returned an invalid repository archive") from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_FILES:
            raise ValueError("Repository archive contains too many files")
        total_size = sum(entry.file_size for entry in entries if not entry.is_dir())
        if total_size > MAX_CONTEXT_BYTES:
            raise ValueError("Expanded repository exceeds the 500 MB build context limit")
        roots = set()
        for entry in entries:
            path = _safe_relative_path(entry.filename, "archive")
            if path == PurePosixPath(".") or not path.parts:
                continue
            roots.add(path.parts[0])
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError("Repository archives containing symbolic links are not supported for builds")
            output = destination.joinpath(*path.parts)
            if not output.resolve().is_relative_to(destination.resolve()):
                raise ValueError("Repository archive contains an unsafe path")
            if entry.is_dir():
                output.mkdir(parents=True, exist_ok=True)
            else:
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, output.open("wb") as target:
                    shutil.copyfileobj(source, target)
                output.chmod(0o755 if mode & 0o111 else 0o644)
        if len(roots) != 1:
            raise ValueError("Repository archive has an unexpected directory structure")
        root = destination / next(iter(roots))
        if not root.is_dir():
            raise ValueError("Repository archive did not contain a source directory")
        return root


def _build_paths(context: Path, dockerfile: DockerfileConfiguration) -> tuple[Path, str]:
    context_rel = _safe_relative_path(dockerfile.build_context_path, "build context")
    dockerfile_rel = _safe_relative_path(dockerfile.dockerfile_path, "Dockerfile")
    context_dir = context if str(context_rel) == "." else context.joinpath(*context_rel.parts)
    if not context_dir.resolve().is_relative_to(context.resolve()):
        raise ValueError("Dockerfile build context is outside the repository")
    try:
        relative_dockerfile = dockerfile_rel.relative_to(context_rel) if str(context_rel) != "." else dockerfile_rel
    except ValueError as exc:
        raise ValueError("Dockerfile is outside its configured build context") from exc
    dockerfile_path = context_dir.joinpath(*relative_dockerfile.parts)
    if not dockerfile_path.resolve().is_relative_to(context.resolve()):
        raise ValueError("Dockerfile is outside the repository")
    dockerfile_path.parent.mkdir(parents=True, exist_ok=True)
    dockerfile_path.write_text(dockerfile.dockerfile_content, encoding="utf-8")
    return context_dir, relative_dockerfile.as_posix()


def docker_daemon_available() -> None:
    try:
        import docker

        client = docker.from_env(timeout=5)
        client.ping()
        client.close()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Docker build service is unavailable. Start Docker and expose its daemon to the ORBIT backend.") from exc


def _append_logs(job_id: int, text: str) -> None:
    if not text:
        return
    with SessionLocal() as db:
        job = db.get(DockerBuildJob, job_id)
        if job is None:
            return
        job.logs = (job.logs + text)[-MAX_LOG_CHARS:]
        db.commit()


def _finish(job_id: int, *, status_name: str, image_id: str | None = None, error: str | None = None) -> None:
    from datetime import datetime, timezone

    with SessionLocal() as db:
        job = db.get(DockerBuildJob, job_id)
        if job is None:
            return
        if job.status == "CANCELLED":
            return
        job.status = status_name
        job.image_id = image_id
        job.error_message = error
        job.finished_at = datetime.now(timezone.utc)
        db.commit()


def execute_docker_build_job(job_id: int) -> None:
    from datetime import datetime, timezone

    client = None
    cancel_event = threading.Event()
    with _active_builds_lock:
        _active_builds[job_id] = (cancel_event, None)
    try:
        with SessionLocal() as db:
            job = db.scalar(select(DockerBuildJob).where(DockerBuildJob.id == job_id).options(joinedload(DockerBuildJob.repository).joinedload(ConnectedRepository.github_connection), joinedload(DockerBuildJob.dockerfile)))
            if job is None:
                return
            if job.status == "CANCELLED":
                return
            repository_row = job.repository
            dockerfile_row = job.dockerfile
            repository = SimpleNamespace(
                owner=repository_row.owner,
                name=repository_row.name,
                selected_branch=repository_row.selected_branch,
                github_connection=SimpleNamespace(installation_id=repository_row.github_connection.installation_id),
            )
            dockerfile = SimpleNamespace(
                id=dockerfile_row.id,
                version=dockerfile_row.version,
                repository_commit_sha=dockerfile_row.repository_commit_sha,
                build_context_path=dockerfile_row.build_context_path,
                dockerfile_path=dockerfile_row.dockerfile_path,
                dockerfile_content=dockerfile_row.dockerfile_content,
                service_name=dockerfile_row.service_name,
            )
            image_tag = job.image_tag
            job.status = "RUNNING"
            job.started_at = datetime.now(timezone.utc)
            job.logs = "Preparing selected branch source archive…\n"
            db.commit()

        archive_ref = dockerfile.repository_commit_sha or repository.selected_branch
        archive_bytes = repository_archive(repository.github_connection, repository.owner, repository.name, archive_ref, max_bytes=MAX_ARCHIVE_BYTES)
        import docker

        client = docker.from_env(timeout=BUILD_TIMEOUT_SECONDS)
        client.ping()
        with tempfile.TemporaryDirectory(prefix="orbit-docker-build-") as temporary_directory:
            root = _extract_archive(archive_bytes, Path(temporary_directory))
            context, dockerfile_relative = _build_paths(root, dockerfile)
            _append_logs(job_id, f"Source archive ready at {archive_ref}. Context: {dockerfile.build_context_path}\nDockerfile: {dockerfile.dockerfile_path}\nImage tag: {image_tag}\n\nStarting Docker build…\n")
            if cancel_event.is_set():
                _finish(job_id, status_name="CANCELLED", error="Build stopped by user")
                return
            started = time.monotonic()
            pending = ""
            last_flush = started
            stream = client.api.build(path=str(context), dockerfile=dockerfile_relative, tag=image_tag, rm=True, forcerm=True, pull=True, decode=True, timeout=BUILD_TIMEOUT_SECONDS)
            with _active_builds_lock:
                _active_builds[job_id] = (cancel_event, stream)
            if cancel_event.is_set():
                response = getattr(getattr(stream, "gi_frame", None), "f_locals", {}).get("response")
                if response is not None:
                    response.close()
                _finish(job_id, status_name="CANCELLED", error="Build stopped by user")
                return
            for event in stream:
                if cancel_event.is_set():
                    break
                if time.monotonic() - started > BUILD_TIMEOUT_SECONDS:
                    raise TimeoutError("Docker build exceeded the 20 minute limit")
                if event.get("error"):
                    pending += f"ERROR: {event['error']}\n"
                    if (event.get("errorDetail") or {}).get("message"):
                        pending += f"{event['errorDetail']['message']}\n"
                    _append_logs(job_id, pending)
                    pending = ""
                    raise RuntimeError(event["error"])
                line = event.get("stream")
                if line is None and event.get("status"):
                    line = event["status"]
                    if event.get("progress"):
                        line += f" {event['progress']}"
                    line += "\n"
                if line:
                    pending += line
                if len(pending) >= 4000 or pending and time.monotonic() - last_flush >= 1:
                    _append_logs(job_id, pending)
                    pending = ""
                    last_flush = time.monotonic()
            if cancel_event.is_set():
                _append_logs(job_id, "\nDocker build stopped by request.\n")
                _finish(job_id, status_name="CANCELLED", error="Build stopped by user")
                return
            _append_logs(job_id, pending + "\nDocker build completed.\n")
            image = client.images.get(image_tag)
            _finish(job_id, status_name="SUCCEEDED", image_id=image.id)
    except Exception as exc:
        if cancel_event.is_set():
            _append_logs(job_id, "\nDocker build stopped by request.\n")
            _finish(job_id, status_name="CANCELLED", error="Build stopped by user")
            return
        message = str(exc) or "Docker build failed"
        _append_logs(job_id, f"\nBuild failed: {message}\n")
        _finish(job_id, status_name="FAILED", error=message[:2000])
    finally:
        with _active_builds_lock:
            _active_builds.pop(job_id, None)
        if client is not None:
            client.close()
