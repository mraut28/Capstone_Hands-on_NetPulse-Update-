import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.main import app
from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import get_service
from app.services.device_service import DeviceService


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setattr("app.main.engine", engine)
    service = DeviceService(InMemoryDeviceRepository())
    app.dependency_overrides[get_service] = lambda: service
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def device():
    return {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }


def test_endpoints_and_transition(client, device):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/devices").json() == []
    assert client.post("/devices", json=device).status_code == 201
    assert client.post("/devices", json=device).status_code == 409
    assert client.get("/devices").json() == [device]
    assert client.get("/devices/RTR-101").json() == device
    for _ in range(2):
        response = client.patch("/devices/RTR-101/status", json={"status": "offline"})
        assert response.status_code == 200
        assert response.json()["status"] == "offline"
    alerts = client.get("/alerts").json()
    assert len(alerts) == 1
    assert alerts[0]["device_id"] == "RTR-101"
    assert client.get("/devices/missing").status_code == 404
    assert (
        client.patch("/devices/missing/status", json={"status": "offline"}).status_code
        == 404
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("ip_address", "192.168.1.999"),
        ("ip_address", "2001:db8::1"),
        ("device_type", "desktop"),
        ("status", "unknown"),
    ],
)
def test_invalid_device_fields_return_422(client, device, field, value):
    device[field] = value
    assert client.post("/devices", json=device).status_code == 422


def test_invalid_status_returns_422(client, device):
    client.post("/devices", json=device)
    assert (
        client.patch("/devices/RTR-101/status", json={"status": "unknown"}).status_code
        == 422
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("device_id", ""),
        ("device_id", "   "),
        ("device_id", "bad id"),
        ("device_id", "x" * 65),
        ("device_id", 123),
        ("name", " "),
        ("name", "x" * 101),
        ("name", "bad\nname"),
        ("name", 123),
        ("ip_address", 3232235777),
    ],
)
def test_invalid_registration_is_rejected_without_changes(client, device, field, value):
    device[field] = value
    assert client.post("/devices", json=device).status_code == 422
    assert client.get("/devices").json() == []


def test_request_validation_and_normalization(client, device):
    assert client.post("/devices", json={}).status_code == 422
    rejected = client.post("/devices", json={**device, "password": "secret"})
    assert rejected.status_code == 422
    assert "secret" not in rejected.text
    response = client.post(
        "/devices",
        json={
            **device,
            "device_id": " RTR-101 ",
            "name": " Branch Router ",
            "ip_address": " 192.168.10.1 ",
        },
    )
    assert response.status_code == 201
    assert response.json() == device
    assert (
        client.patch(
            "/devices/RTR-101/status", json={"status": "offline", "extra": True}
        ).status_code
        == 422
    )
    assert client.get("/devices/RTR-101").json()["status"] == "online"


def test_validation_errors_do_not_echo_input(client, device):
    response = client.post("/devices", json={**device, "device_type": "secret-value"})
    assert response.status_code == 422
    assert "secret-value" not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "device_type"]


def test_openapi_contract(client):
    schema = client.get("/openapi.json").json()
    assert sum(len(operations) for operations in schema["paths"].values()) == 9
    assert "/analytics/devices" in schema["paths"]
    assert "409" in schema["paths"]["/devices"]["post"]["responses"]
    assert "404" in schema["paths"]["/devices/{device_id}"]["get"]["responses"]
    assert "404" in schema["paths"]["/devices/{device_id}/status"]["patch"]["responses"]
    assert schema["components"]["schemas"]["DeviceCreate"]["examples"]
    assert schema["components"]["schemas"]["StatusUpdate"]["examples"]
    assert client.get("/docs").status_code == 200


def test_summary_and_probe(client, device):
    assert client.post("/devices", json=device).status_code == 201
    switch = {**device, "device_id": "SW-102", "device_type": "switch"}
    assert client.post("/devices", json=switch).status_code == 201
    assert client.get("/devices/summary").json() == {
        "total_devices": 2,
        "online_count": 2,
        "offline_count": 0,
        "device_types": ["router", "switch"],
    }
    assert client.get("/devices/RTR-101/probe").json() == {
        "device_id": "RTR-101",
        "simulated": True,
        "reachable": True,
    }
    assert client.get("/devices/RTR-101").json() == device
    assert client.get("/alerts").json() == []
    assert client.get("/devices/missing/probe").status_code == 404
    assert (
        client.patch("/devices/RTR-101/status", json={"status": "offline"}).status_code
        == 200
    )
    assert client.get("/devices/summary").json() == {
        "total_devices": 2,
        "online_count": 1,
        "offline_count": 1,
        "device_types": ["router", "switch"],
    }
    assert (
        client.patch("/devices/RTR-101/status", json={"status": "offline"}).status_code
        == 200
    )
    alerts = client.get("/alerts").json()
    assert len(alerts) == 1
    assert alerts[0]["device_id"] == "RTR-101"
    assert client.get("/devices/RTR-101/probe").json()["simulated"] is True
    assert client.get("/devices/RTR-101").json()["status"] == "offline"
    assert client.get("/alerts").json() == alerts
