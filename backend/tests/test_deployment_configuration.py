import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

import pytest
from fastapi import HTTPException

from app.api import deployments
from app.database.base import Base
from app.database.connection import SessionLocal, engine
from app.models.deployment import KubernetesConfiguration
from app.models.github import ConnectedRepository, GitHubConnection
from app.models.user import User

Base.metadata.create_all(bind=engine)


def make_repo(email: str):
    db = SessionLocal()
    user = User(full_name="Kubernetes Test", email=email, hashed_password="unused")
    db.add(user); db.commit(); db.refresh(user)
    connection = GitHubConnection(user_id=user.id, github_user_id=user.id, github_username="test", installation_id=user.id, encrypted_access_token="unused", status="connected")
    db.add(connection); db.commit(); db.refresh(connection)
    repo = ConnectedRepository(user_id=user.id, github_connection_id=connection.id, repository_id=900000 + user.id, owner="test", name="repo", full_name="test/repo", clone_url="https://github.com/test/repo", html_url="https://github.com/test/repo", default_branch="main", selected_branch="main")
    db.add(repo); db.commit(); db.refresh(repo)
    config = KubernetesConfiguration(user_id=user.id, repository_connection_id=repo.id, branch_name="main", version=1, files=[{"path": "kubernetes/deployment.yaml", "content": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec: {}\n"}], source="ORBIT_DRAFT", validation_status="NOT_VALIDATED", validation_result={})
    db.add(config); db.commit(); db.refresh(config)
    return db, user, repo, config


def test_kubernetes_config_validation_and_approval_are_versioned_and_owned():
    db, owner, repo, config = make_repo("kube-owner@example.com")
    try:
        validated = deployments.validate_kubernetes_configuration(config.id, db, owner)
        assert validated["validation_status"] == "PASSED"
        assert validated["validation_result"]["schema_validation"] == "not_performed"
        approved = deployments.approve_kubernetes_configuration(config.id, db, owner)
        assert approved["approved"] is True
        stranger = User(full_name="Other", email="kube-other@example.com", hashed_password="unused")
        db.add(stranger); db.commit(); db.refresh(stranger)
        with pytest.raises(HTTPException) as error:
            deployments.validate_kubernetes_configuration(config.id, db, stranger)
        assert error.value.status_code == 404
    finally:
        db.close()


def test_invalid_kubernetes_metadata_is_not_approved():
    db, owner, repo, config = make_repo("kube-invalid@example.com")
    try:
        config.files = [{"path": "bad.yaml", "content": "apiVersion: v1\nkind: Service\nspec: {}\n"}]
        db.commit()
        validated = deployments.validate_kubernetes_configuration(config.id, db, owner)
        assert validated["validation_status"] == "FAILED"
        assert validated["validation_result"]["errors"]
        with pytest.raises(HTTPException) as error:
            deployments.approve_kubernetes_configuration(config.id, db, owner)
        assert error.value.status_code == 409
    finally:
        db.close()
