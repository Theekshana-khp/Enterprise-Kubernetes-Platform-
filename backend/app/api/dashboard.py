from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.deployment import Deployment
from app.models.project import Project
from app.models.user import User
from app.schemas.dashboard import ActivityResponse, DashboardOverview, ProjectResponse
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/overview", response_model=DashboardOverview)
def overview(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    total_projects = db.scalar(select(func.count(Project.id)).where(Project.created_by == current_user.id)) or 0
    active_deployments = db.scalar(select(func.count(Deployment.id)).join(Project).where(Project.created_by == current_user.id, Deployment.status.in_(["active", "running", "succeeded"]))) or 0
    running_applications = db.scalar(select(func.count(Deployment.id)).join(Project).where(Project.created_by == current_user.id, Deployment.status == "running")) or 0
    failed_deployments = db.scalar(select(func.count(Deployment.id)).join(Project).where(Project.created_by == current_user.id, Deployment.status == "failed")) or 0
    return DashboardOverview(total_projects=total_projects, active_deployments=active_deployments, running_applications=running_applications, failed_deployments=failed_deployments)


@router.get("/recent-projects", response_model=list[ProjectResponse])
def recent_projects(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    projects = db.scalars(select(Project).where(Project.created_by == current_user.id).order_by(Project.updated_at.desc()).limit(5)).all()
    return projects


@router.get("/recent-activities", response_model=list[ActivityResponse])
def recent_activities(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    projects = db.scalars(select(Project).where(Project.created_by == current_user.id).order_by(Project.created_at.desc()).limit(3)).all()
    if projects:
        return [ActivityResponse(id=f"project-{project.id}", title="Project record created", detail=project.name, type="project", timestamp=project.created_at) for project in projects]
    now = datetime.now(timezone.utc)
    return [ActivityResponse(id="demo-1", title="Demo activity", detail="No project activity has been recorded yet", type="demo", timestamp=now)]
