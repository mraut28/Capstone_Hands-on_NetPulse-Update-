import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.main import app
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    monkeypatch.setattr("app.main.engine", engine)
    monkeypatch.setattr("app.db.database.SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()


def test_database_backed_workflow(client):
    device = {
        "device_id": "RTR-101", "name": "Branch Router", "device_type": "router",
        "ip_address": "192.168.10.1", "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    assert client.post("/devices", json=device).status_code == 409
    assert client.get("/devices").json() == [device]
    assert client.get("/devices/RTR-101").json() == device
    assert client.get("/devices/summary").json()["total_devices"] == 1
    assert client.get("/devices/missing").status_code == 404
    assert client.patch("/devices/missing/status", json={"status": "offline"}).status_code == 404
    for _ in range(2):
        assert client.patch("/devices/RTR-101/status", json={"status": "offline"}).json()["status"] == "offline"
    assert len(client.get("/alerts").json()) == 1
    assert client.get("/devices/RTR-101/probe").json() == {
        "device_id": "RTR-101", "simulated": True, "reachable": True,
    }
    assert client.get("/devices/RTR-101").json()["status"] == "offline"
    assert len(client.get("/alerts").json()) == 1
    assert client.get("/devices/summary").json() == {
        "total_devices": 1, "online_count": 0, "offline_count": 1, "device_types": ["router"],
    }


def test_initial_offline_and_validation_with_database(client):
    device = {
        "device_id": "RTR-101", "name": "Branch Router", "device_type": "router",
        "ip_address": "192.168.10.1", "status": "offline",
    }
    assert client.post("/devices", json={**device, "ip_address": "999.1.1.1"}).status_code == 422
    assert client.post("/devices", json=device).status_code == 201
    assert client.patch("/devices/RTR-101/status", json={"status": "invalid"}).status_code == 422
    assert client.patch("/devices/RTR-101/status", json={"status": "offline"}).status_code == 200
    assert client.get("/alerts").json() == []


def test_staged_status_and_alert_roll_back_together(client, monkeypatch):
    device = {
        "device_id": "RTR-101", "name": "Branch Router", "device_type": "router",
        "ip_address": "192.168.10.1", "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    original_save_alert = SQLAlchemyDeviceRepository.save_alert

    def fail_after_staging(repository, alert):
        original_save_alert(repository, alert)
        repository._session.flush()
        raise RuntimeError("Injected failure after staging")

    monkeypatch.setattr(SQLAlchemyDeviceRepository, "save_alert", fail_after_staging)
    with pytest.raises(RuntimeError, match="Injected failure"):
        client.patch("/devices/RTR-101/status", json={"status": "offline"})
    assert client.get("/devices/RTR-101").json()["status"] == "online"
    assert client.get("/alerts").json() == []


def test_commit_failure_does_not_send_success(client, monkeypatch):
    device = {
        "device_id": "RTR-101", "name": "Branch Router", "device_type": "router",
        "ip_address": "192.168.10.1", "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    original_commit = Session.commit

    def fail_commit(session):
        session.flush()
        raise RuntimeError("Injected commit failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="Injected commit failure"):
        client.patch("/devices/RTR-101/status", json={"status": "offline"})
    monkeypatch.setattr(Session, "commit", original_commit)
    assert client.get("/devices/RTR-101").json()["status"] == "online"
    assert client.get("/alerts").json() == []