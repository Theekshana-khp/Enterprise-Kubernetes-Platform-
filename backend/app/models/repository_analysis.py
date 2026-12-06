from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class RepositoryAnalysis(Base):
    __tablename__ = "repository_analysis"

    id: Mapped[int] = mapped_column(primary_key=True)
    repository_connection_id: Mapped[int] = mapped_column(ForeignKey("connected_repositories.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    detected_languages: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    detected_frameworks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    build_tools: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    has_dockerfile: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_docker_compose: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_github_actions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    project_structure: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    analysis_result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    repository = relationship("ConnectedRepository", back_populates="analyses")
    services = relationship("RepositoryService", back_populates="analysis", cascade="all, delete-orphan")


class RepositoryService(Base):
    __tablename__ = "repository_services"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("repository_analysis.id", ondelete="CASCADE"), index=True)
    service_name: Mapped[str] = mapped_column(String(255), nullable=False)
    service_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    language: Mapped[str | None] = mapped_column(String(100), nullable=True)
    framework: Mapped[str | None] = mapped_column(String(100), nullable=True)
    build_tool: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dockerfile_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    entry_point: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detection_confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    detection_evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    analysis = relationship("RepositoryAnalysis", back_populates="services")


class RepositoryBranch(Base):
    __tablename__ = "repository_branches"

    id: Mapped[int] = mapped_column(primary_key=True)
    connected_repository_id: Mapped[int] = mapped_column(ForeignKey("connected_repositories.id", ondelete="CASCADE"), index=True)
    branch_name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    repository = relationship("ConnectedRepository", back_populates="branches")
