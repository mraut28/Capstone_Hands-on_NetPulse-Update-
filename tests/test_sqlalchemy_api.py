import io
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import get_session
from app.db.models import DeviceRow
from app.main import app
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    monkeypatch.setattr("app.main.engine", engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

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
        engine.dispose()


@pytest.fixture
def log_stream():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("netpulse")
    logger.addHandler(handler)
    try:
        yield stream
    finally:
        logger.removeHandler(handler)
        handler.close()


def test_database_backed_workflow(client):
    device = {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    assert client.post("/devices", json=device).status_code == 409
    assert client.get("/devices").json() == [device]
    assert client.get("/devices/RTR-101").json() == device
    assert client.get("/devices/summary").json()["total_devices"] == 1
    assert client.get("/devices/missing").status_code == 404
    assert (
        client.patch("/devices/missing/status", json={"status": "offline"}).status_code
        == 404
    )
    for _ in range(2):
        assert (
            client.patch("/devices/RTR-101/status", json={"status": "offline"}).json()[
                "status"
            ]
            == "offline"
        )
    assert len(client.get("/alerts").json()) == 1
    assert client.get("/devices/RTR-101/probe").json() == {
        "device_id": "RTR-101",
        "simulated": True,
        "reachable": True,
    }
    assert client.get("/devices/RTR-101").json()["status"] == "offline"
    assert len(client.get("/alerts").json()) == 1
    assert client.get("/devices/summary").json() == {
        "total_devices": 1,
        "online_count": 0,
        "offline_count": 1,
        "device_types": ["router"],
    }


def test_initial_offline_and_validation_with_database(client):
    device = {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "offline",
    }
    assert (
        client.post("/devices", json={**device, "ip_address": "999.1.1.1"}).status_code
        == 422
    )
    assert client.post("/devices", json=device).status_code == 201
    assert (
        client.patch("/devices/RTR-101/status", json={"status": "invalid"}).status_code
        == 422
    )
    assert (
        client.patch("/devices/RTR-101/status", json={"status": "offline"}).status_code
        == 200
    )
    assert client.get("/alerts").json() == []


def test_duplicate_registration_race_returns_conflict(client, monkeypatch):
    device = {
        "device_id": "RTR-RACE",
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    with monkeypatch.context() as patch:
        patch.setattr(
            SQLAlchemyDeviceRepository, "get_device", lambda self, device_id: None
        )
        response = client.post("/devices", json={**device, "name": "Other Router"})
    assert response.status_code == 409
    assert client.get("/devices/RTR-RACE").json() == device


def test_existing_device_remains_readable_after_validation_change(client):
    session_generator = app.dependency_overrides[get_session]()
    session = next(session_generator)
    try:
        session.add(
            DeviceRow(
                device_id="legacy device",
                name="",
                device_type="router",
                ip_address="192.168.10.1",
                status="online",
            )
        )
        session.commit()
    finally:
        session_generator.close()
    assert client.get("/devices").json()[0]["device_id"] == "legacy device"


def test_registration_and_missing_device_logging(client, log_stream):
    device = {
        "device_id": "RTR-LOG",
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    assert client.get("/devices/unknown-404").status_code == 404
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    business_events = [event for event in events if "device_id" in event]
    assert [
        (event["event"], event["level"], event["device_id"])
        for event in business_events
    ] == [
        ("device_registration_requested", "info", "RTR-LOG"),
        ("device_registered", "info", "RTR-LOG"),
        ("device_request_failed", "warning", "unknown-404"),
    ]
    assert all("timestamp" in event for event in events)
    assert all(re.fullmatch(r"[a-f0-9]{32}", event["request_id"]) for event in events)


def test_status_and_alert_events_share_request_id(client, log_stream):
    device = {
        "device_id": "RTR-TRACE",
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    headers = {"X-Request-ID": "lab-trace-201"}
    for _ in range(2):
        response = client.patch(
            "/devices/RTR-TRACE/status", json={"status": "offline"}, headers=headers
        )
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == headers["X-Request-ID"]
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    matching = [event for event in events if event["request_id"] == "lab-trace-201"]
    business_events = [
        event for event in matching if event["event"] != "request_completed"
    ]
    assert [event["event"] for event in business_events] == [
        "device_status_changed",
        "offline_alert_created",
    ]
    assert all(event["device_id"] == "RTR-TRACE" for event in business_events)
    assert (
        len([event for event in matching if event["event"] == "request_completed"]) == 2
    )
    assert len(client.get("/alerts").json()) == 1


def test_request_id_validation(client):
    generated = client.get("/health").headers["X-Request-ID"]
    supplied = client.get("/health", headers={"X-Request-ID": "lab-trace-101"}).headers[
        "X-Request-ID"
    ]
    invalid = client.get("/health", headers={"X-Request-ID": "bad id"}).headers[
        "X-Request-ID"
    ]
    oversized = client.get("/health", headers={"X-Request-ID": "a" * 65}).headers[
        "X-Request-ID"
    ]
    assert re.fullmatch(r"[a-f0-9]{32}", generated)
    assert supplied == "lab-trace-101"
    assert re.fullmatch(r"[a-f0-9]{32}", invalid)
    assert re.fullmatch(r"[a-f0-9]{32}", oversized)
    assert len({generated, invalid, oversized}) == 3


def test_handled_errors_and_request_completion(client, log_stream):
    response = client.get(
        "/devices/unknown-404?token=DEMO-DO-NOT-USE",
        headers={"X-Request-ID": "lab-trace-301"},
    )
    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == "lab-trace-301"
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    assert [event["event"] for event in events] == [
        "device_request_failed",
        "request_completed",
    ]
    assert events[0]["level"] == "warning"
    assert events[0]["error_type"] == "DeviceNotFoundError"
    assert events[0]["device_id"] == "unknown-404"
    assert events[1]["status_code"] == 404
    assert events[1]["path"] == "/devices/{device_id}"
    assert events[1]["duration_ms"] >= 0
    assert all(event["request_id"] == "lab-trace-301" for event in events)
    assert "DEMO-DO-NOT-USE" not in log_stream.getvalue()


def test_duplicate_registration_logs_one_warning(client, log_stream):
    device = {
        "device_id": "RTR-DUP",
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201
    response = client.post(
        "/devices", json=device, headers={"X-Request-ID": "duplicate-check"}
    )
    assert response.status_code == 409
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    matching = [event for event in events if event["request_id"] == "duplicate-check"]
    warnings = [event for event in matching if event["level"] == "warning"]
    assert len(warnings) == 1
    assert warnings[0]["error_type"] == "DeviceAlreadyExistsError"
    assert warnings[0]["device_id"] == "RTR-DUP"
    assert [
        event["status_code"]
        for event in matching
        if event["event"] == "request_completed"
    ] == [409]


def test_concurrent_request_ids_do_not_leak(client, log_stream):
    request_ids = [f"concurrent-{number}" for number in range(8)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(
            executor.map(
                lambda request_id: client.get(
                    "/health", headers={"X-Request-ID": request_id}
                ),
                request_ids,
            )
        )
    assert [response.headers["X-Request-ID"] for response in responses] == request_ids
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    completed = [event for event in events if event["event"] == "request_completed"]
    assert sorted(event["request_id"] for event in completed) == sorted(request_ids)
    assert all(event["path"] == "/health" for event in completed)


def test_unsafe_device_id_is_not_logged(client, log_stream):
    response = client.get(
        "/devices/unsafe%20device", headers={"X-Request-ID": "safe-id"}
    )
    assert response.status_code == 404
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    warning = next(event for event in events if event["level"] == "warning")
    assert warning["device_id"] == "[redacted]"
    assert "unsafe device" not in log_stream.getvalue()


def test_unexpected_error_is_safe_and_traced(client, log_stream, monkeypatch):
    device = {
        "device_id": "RTR-FAIL",
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
    }
    assert client.post("/devices", json=device).status_code == 201

    def fail_with_sensitive_message(repository, alert):
        raise RuntimeError("token=DEMO-DO-NOT-USE")

    monkeypatch.setattr(
        SQLAlchemyDeviceRepository, "save_alert", fail_with_sensitive_message
    )
    with TestClient(app, raise_server_exceptions=False) as failing_client:
        response = failing_client.patch(
            "/devices/RTR-FAIL/status",
            json={"status": "offline"},
            headers={"X-Request-ID": "lab-failure"},
        )
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "lab-failure"
    events = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    failures = [event for event in events if event["request_id"] == "lab-failure"]
    error = next(event for event in failures if event["event"] == "request_failed")
    assert error["level"] == "error"
    assert error["error_type"] == "RuntimeError"
    assert error["stack_trace"]
    assert [
        event["status_code"]
        for event in failures
        if event["event"] == "request_completed"
    ] == [500]
    assert "DEMO-DO-NOT-USE" not in log_stream.getvalue()
    assert client.get("/devices/RTR-FAIL").json()["status"] == "online"
    assert client.get("/alerts").json() == []


def test_rendered_json_redacts_sensitive_fields(client, log_stream):
    structlog.get_logger("netpulse.test").info(
        "redaction_demo",
        token="DEMO-DO-NOT-USE",
        API_KEY="fake-key",
        device_id="RTR-TEST",
    )
    output = log_stream.getvalue()
    event = json.loads(output.splitlines()[-1])
    assert event["token"] == "***"
    assert event["API_KEY"] == "***"
    assert event["device_id"] == "RTR-TEST"
    assert "DEMO-DO-NOT-USE" not in output
    assert "fake-key" not in output


def test_staged_status_and_alert_roll_back_together(client, monkeypatch):
    device = {
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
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
        "device_id": "RTR-101",
        "name": "Branch Router",
        "device_type": "router",
        "ip_address": "192.168.10.1",
        "status": "online",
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
