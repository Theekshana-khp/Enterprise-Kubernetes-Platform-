import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from fastapi.testclient import TestClient

from app.database.base import Base
from app.database.connection import engine
from app.main import app

Base.metadata.create_all(bind=engine)
client = TestClient(app)


def test_health_and_registration_flow():
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["database"] in ("CONNECTED", "DISCONNECTED")

    registration = client.post("/api/auth/register", json={"full_name":"Test User","email":"test@example.com","password":"StrongPass123"})
    assert registration.status_code == 201

    duplicate = client.post("/api/auth/register", json={"full_name":"Test User","email":"test@example.com","password":"StrongPass123"})
    assert duplicate.status_code == 409


def test_login_and_protected_dashboard():
    login = client.post("/api/auth/login", data={"username":"test@example.com","password":"StrongPass123"})
    assert login.status_code == 200
    token = login.json()["access_token"]

    wrong = client.post("/api/auth/login", data={"username":"test@example.com","password":"wrong-password"})
    assert wrong.status_code == 401

    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200

    overview = client.get("/api/dashboard/overview", headers=headers)
    assert overview.status_code == 200
    assert overview.json() == {"total_projects":0,"active_deployments":0,"running_applications":0,"failed_deployments":0,"cluster_status":"NOT_CONNECTED"}

    protected = client.get("/api/dashboard/overview")
    assert protected.status_code == 401
