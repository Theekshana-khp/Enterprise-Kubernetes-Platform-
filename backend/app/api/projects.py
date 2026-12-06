from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.project import Project
from app.models.user import User
from app.schemas.dashboard import ProjectCreate, ProjectResponse
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=list[ProjectResponse])
def list_projects(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    projects = db.scalars(select(Project).where(Project.created_by == current_user.id).order_by(Project.updated_at.desc())).all()
    return projects


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    project = Project(name=payload.name, description=payload.description, repository_url=payload.repository_url, branch=payload.branch, status="active", created_by=current_user.id)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project
