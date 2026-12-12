from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class DockerfileConfiguration(Base):
    __tablename__ = "dockerfile_configurations"
    __table_args__ = (
        Index("ix_dockerfile_repository_branch_path", "repository_connection_id", "branch_name", "dockerfile_path"),
        Index("uq_dockerfile_selected_service", "repository_connection_id", "branch_name", "repository_service_id", unique=True, postgresql_where=text("is_selected = true AND repository_service_id IS NOT NULL"), sqlite_where=text("is_selected = 1 AND repository_service_id IS NOT NULL")),
        UniqueConstraint("repository_connection_id", "branch_name", "dockerfile_path", "version", name="uq_dockerfile_repository_branch_path_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    repository_connection_id: Mapped[int] = mapped_column(ForeignKey("connected_repositories.id", ondelete="CASCADE"), index=True)
    repository_analysis_id: Mapped[int | None] = mapped_column(ForeignKey("repository_analysis.id", ondelete="SET NULL"), nullable=True, index=True)
    repository_service_id: Mapped[int | None] = mapped_column(ForeignKey("repository_services.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    dockerfile_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    dockerfile_name: Mapped[str] = mapped_column(String(255), nullable=False)
    build_context_path: Mapped[str] = mapped_column(String(1024), nullable=False, default=".")
    service_name: Mapped[str] = mapped_column(String(255), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DETECTED")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dockerfile_content: Mapped[str] = mapped_column(Text, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    repository_blob_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    repository_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_orbit_managed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    selected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_VALIDATED")
    validation_result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    validation_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    repository = relationship("ConnectedRepository")
    analysis = relationship("RepositoryAnalysis")
    service = relationship("RepositoryService")
