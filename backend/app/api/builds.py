from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dockerfiles import _ensure_approvable
from app.api.repositories import get_repository
from app.database.connection import get_db
from app.models.docker_build import DockerBuildJob
from app.models.dockerfile import DockerfileConfiguration
from app.models.repository_analysis import RepositoryAnalysis, RepositoryService
from app.models.user import User
from app.schemas.docker_build import DockerBuildJobResponse
from app.services.auth_service import get_current_user
from app.services.docker_build_service import cancel_docker_build, docker_daemon_available, docker_image_tag, execute_docker_build_job

router = APIRouter(prefix="/builds", tags=["Docker builds"])


@router.post("/repositories/{repository_id}/dockerfiles/{dockerfile_id}", response_model=DockerBuildJobResponse, status_code=status.HTTP_202_ACCEPTED)
def start_docker_build(repository_id: int, dockerfile_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    dockerfile = db.scalar(select(DockerfileConfiguration).where(DockerfileConfiguration.id == dockerfile_id, DockerfileConfiguration.repository_connection_id == repository.id))
    if dockerfile is None:
        raise HTTPException(status_code=404, detail="Dockerfile configuration was not found")
    if dockerfile.branch_name != repository.selected_branch:
        raise HTTPException(status_code=409, detail="This Dockerfile targets a different branch. Rescan and approve a current version before building.")
    if dockerfile.status != "APPROVED" or not dockerfile.is_selected:
        raise HTTPException(status_code=409, detail="Select an approved Dockerfile for this service before building.")
    if dockerfile.validation_status not in {"PASSED", "WARNING"}:
        raise HTTPException(status_code=409, detail="Resolve Dockerfile validation issues before building.")
    _ensure_approvable(db, repository, dockerfile, acknowledge_warnings=True)
    if dockerfile.repository_service_id is not None:
        service = db.get(RepositoryService, dockerfile.repository_service_id)
        latest = db.scalar(select(RepositoryAnalysis).where(RepositoryAnalysis.repository_connection_id == repository.id).order_by(RepositoryAnalysis.created_at.desc()))
        if service is None or latest is None or latest.status != "completed" or service.analysis_id != latest.id:
            raise HTTPException(status_code=409, detail="Repository analysis changed. Re-analyse the repository and approve a current Dockerfile before building.")
    running = db.scalar(select(DockerBuildJob).where(DockerBuildJob.user_id == current_user.id, DockerBuildJob.dockerfile_configuration_id == dockerfile.id, DockerBuildJob.status.in_(["QUEUED", "RUNNING"])) )
    if running is not None:
        raise HTTPException(status_code=409, detail="A build for this Dockerfile is already running")
    docker_daemon_available()
    job = DockerBuildJob(user_id=current_user.id, repository_connection_id=repository.id, dockerfile_configuration_id=dockerfile.id, image_tag=docker_image_tag(repository, dockerfile), status="QUEUED", logs="Build queued.\n")
    db.add(job)
    db.commit()
    db.refresh(job)
    background_tasks.add_task(execute_docker_build_job, job.id)
    return job


@router.get("/jobs/{job_id}", response_model=DockerBuildJobResponse)
def get_docker_build_job(job_id: int, after: int = Query(default=0, ge=0), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    job = db.scalar(select(DockerBuildJob).where(DockerBuildJob.id == job_id, DockerBuildJob.user_id == current_user.id))
    if job is None:
        raise HTTPException(status_code=404, detail="Docker build job was not found")
    response = DockerBuildJobResponse.model_validate(job).model_dump()
    response["log_resync"] = after > len(job.logs)
    response["logs"] = job.logs if response["log_resync"] else job.logs[after:]
    return response


@router.post("/jobs/{job_id}/cancel", response_model=DockerBuildJobResponse)
def stop_docker_build_job(job_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    job = db.scalar(select(DockerBuildJob).where(DockerBuildJob.id == job_id, DockerBuildJob.user_id == current_user.id))
    if job is None:
        raise HTTPException(status_code=404, detail="Docker build job was not found")
    if job.status not in {"QUEUED", "RUNNING"}:
        raise HTTPException(status_code=409, detail="This Docker build is no longer running")
    cancel_docker_build(job_id)
    from datetime import datetime, timezone

    job.status = "CANCELLED"
    job.error_message = "Build stopped by user"
    job.finished_at = datetime.now(timezone.utc)
    job.logs = (job.logs + "\nBuild stop requested.\n")[-1_000_000:]
    db.commit()
    db.refresh(job)
    return job


@router.get("/repositories/{repository_id}/jobs", response_model=list[DockerBuildJobResponse])
def list_docker_build_jobs(repository_id: int, dockerfile_id: int = Query(gt=0), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    repository = get_repository(db, current_user, repository_id)
    query = select(DockerBuildJob).where(DockerBuildJob.repository_connection_id == repository.id, DockerBuildJob.user_id == current_user.id, DockerBuildJob.dockerfile_configuration_id == dockerfile_id)
    return list(db.scalars(query.order_by(DockerBuildJob.created_at.desc()).limit(1)).all())
