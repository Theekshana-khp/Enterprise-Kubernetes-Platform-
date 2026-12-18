import os
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.api import local_agent
from app.database.base import Base
from app.database.connection import SessionLocal, engine
from app.models.deployment import AgentConnection, AgentPairing, LocalAgent
from app.models.user import User

Base.metadata.create_all(bind=engine)


def owner(email: str):
    db = SessionLocal()
    user = User(full_name="Agent Test", email=email, hashed_password="unused")
    db.add(user); db.commit(); db.refresh(user)
    return db, user


def test_pairing_registration_is_single_use_and_token_is_stored_as_hash():
    db, user = owner("pairing-test@example.com")
    try:
        pairing = local_agent.create_pairing(db, user)
        registered = local_agent.register_agent({"pairing_code": pairing["pairing_code"], "name": "dev-host"}, db)
        record = db.get(LocalAgent, registered["agent_id"])
        assert registered["approved"] is False
        assert record.token_hash != registered["agent_token"]
        assert local_agent._digest(registered["agent_token"]) == record.token_hash
        rotated = local_agent.rotate_agent_credential(db, record)
        assert rotated["agent_token"] != registered["agent_token"]
        assert record.token_hash == local_agent._digest(rotated["agent_token"])
        assert local_agent._agent_token(f"Bearer {registered['agent_token']}", db).id == record.id
        with pytest.raises(HTTPException) as error:
            local_agent.register_agent({"pairing_code": pairing["pairing_code"]}, db)
        assert error.value.status_code == 401
    finally:
        db.close()


def test_expired_pairing_code_is_rejected():
    db, user = owner("pairing-expired@example.com")
    try:
        code = "test-expired-secret-code"
        db.add(AgentPairing(user_id=user.id, code_hash=local_agent._digest(code), expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        db.commit()
        with pytest.raises(HTTPException) as error:
            local_agent.register_agent({"pairing_code": code}, db)
        assert error.value.status_code == 401
    finally:
        db.close()


def test_heartbeat_updates_agent_and_detected_cluster_without_credentials():
    db, user = owner("agent-heartbeat@example.com")
    try:
        record = LocalAgent(user_id=user.id, name="host", token_hash="a" * 64, status="PENDING", approved=False, capabilities=[])
        db.add(record); db.commit(); db.refresh(record)
        result = local_agent.heartbeat({"agent_version": "0.1", "platform": "Linux", "capabilities": ["cluster_status"], "clusters": [{"context": "kind-dev", "cluster_name": "dev", "type": "Kind", "status": "READY", "metadata": {"version": "v1.30", "nodes": []}}]}, db, record)
        assert result["approved"] is False
        assert record.status == "PENDING"
        cluster = db.query(local_agent.KubernetesClusterConnection).filter_by(context_name="kind-dev").one()
        assert cluster.metadata_json["version"] == "v1.30"
        assert not hasattr(cluster, "kubeconfig")
        assert db.query(AgentConnection).count() == 0
        record.approved = True; record.status = "DISCONNECTED"; db.commit()
        local_agent.heartbeat({"agent_version": "0.1", "platform": "Linux", "clusters": []}, db, record)
        assert record.status == "CONNECTED"
        assert db.query(AgentConnection).filter_by(status="CONNECTED").count() == 1
    finally:
        db.close()


def test_revoked_agent_bearer_is_rejected():
    db, user = owner("agent-revoked@example.com")
    try:
        token = "secret-agent-token"
        agent = LocalAgent(user_id=user.id, name="host", token_hash=local_agent._digest(token), status="CONNECTED", approved=True, capabilities=[])
        db.add(agent); db.commit()
        db.refresh(agent)
        response = local_agent.revoke_agent(agent.id, db, user)
        assert response["revoked"] is True
        with pytest.raises(HTTPException) as error:
            local_agent._agent_token(f"Bearer {token}", db)
        assert error.value.status_code == 401
    finally:
        db.close()
