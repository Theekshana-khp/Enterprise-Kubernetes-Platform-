from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.projects import router as projects_router
from app.api.github import router as github_router
from app.api.repositories import router as repository_analysis_router
from app.api.dockerfiles import router as dockerfile_router
from app.api.builds import router as builds_router
from app.api.deployments import router as deployments_router
from app.api.local_agent import router as local_agent_router
from app.core.config import settings
from app.database.connection import engine

app = FastAPI(title="ORBIT API", version="1.0.0")

app.include_router(auth_router, prefix="/api")
app.include_router(dashboard_router, prefix="/api")
app.include_router(projects_router, prefix="/api")
app.include_router(github_router, prefix="/api")
app.include_router(repository_analysis_router, prefix="/api")
app.include_router(dockerfile_router, prefix="/api")
app.include_router(builds_router, prefix="/api")
app.include_router(deployments_router, prefix="/api")
app.include_router(local_agent_router, prefix="/api")


@app.get("/api/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "UP", "database": "CONNECTED"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is not ready") from exc


# Wrap the complete FastAPI app so even unexpected 500 responses carry CORS
# headers. Otherwise the browser hides the real API error as a CORS failure.
app = CORSMiddleware(
    app=app,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
