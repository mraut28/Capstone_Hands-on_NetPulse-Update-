import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base, get_session
from app.main import app

SEED_PATH = Path(__file__).resolve().parent.parent / "scripts" / "seed_devices.py"


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def seed_module():
    spec = importlib.util.spec_from_file_location("seed_devices", SEED_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def client(sessions, monkeypatch):
    monkeypatch.setattr("app.main.engine", sessions.kw["bind"])

    def override_get_session():
        session = sessions()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)


def run_seed(seed_module, sessions):
    with sessions.begin() as session:
        return seed_module.seed(session)


def test_seed_is_idempotent_and_preserves_existing(client, sessions, seed_module):
    original = {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=original).status_code == 201
    assert run_seed(seed_module, sessions) == (15, 0)
    assert run_seed(seed_module, sessions) == (0, 15)
    devices = client.get("/devices").json()
    assert len(devices) == 16
    assert original in devices
    assert sum(device["status"] == "online" for device in devices) == 12
    assert client.get("/alerts").json() == []


def test_list_filters_and_pagination(client, sessions, seed_module):
    run_seed(seed_module, sessions)
    assert len(client.get("/devices").json()) == 15
    assert {d["status"] for d in client.get("/devices?status=offline").json()} == {
        "offline"
    }
    assert len(client.get("/devices?status=offline").json()) == 4
    assert {
        d["device_type"] for d in client.get("/devices?device_type=router").json()
    } == {"router"}
    assert {d["name"] for d in client.get("/devices?search=cisco").json()} == {
        "Cisco-Core-Router-01",
        "Cisco-Edge-Switch-01",
    }
    assert [
        d["device_id"]
        for d in client.get(
            "/devices?search=cisco&status=online&device_type=router"
        ).json()
    ] == ["DEMO-01"]
    assert client.get("/devices?search=NoSuchDevice").json() == []
    ids = [d["device_id"] for d in client.get("/devices").json()]
    assert ids == sorted(ids)
    assert [
        d["device_id"] for d in client.get("/devices?limit=5&offset=5").json()
    ] == ids[5:10]
    assert [d["device_id"] for d in client.get("/devices?offset=10").json()] == ids[10:]
    assert [d["device_id"] for d in client.get("/devices?limit=3").json()] == ids[:3]


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=101", "offset=-1", "status=unknown", "device_type=desktop"],
)
def test_invalid_list_parameters_return_422(client, query):
    response = client.get(f"/devices?{query}")
    assert response.status_code == 422
    assert "X-Request-ID" in response.headers
