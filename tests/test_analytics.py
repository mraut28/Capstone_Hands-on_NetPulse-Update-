from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import get_session
from app.db.models import AlertRow, DeviceRow
from app.main import app


@pytest.fixture
def analytics_client(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'analytics-test.db'}",
        connect_args={"check_same_thread": False},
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
        with TestClient(app) as client:
            yield client, sessions
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def test_analytics_returns_zeroes_for_empty_database(analytics_client):
    client, _ = analytics_client

    response = client.get("/analytics/devices")

    assert response.status_code == 200
    assert response.json() == {
        "total_devices": 0,
        "online_count": 0,
        "offline_count": 0,
        "device_type_counts": [
            {"device_type": "router", "online_count": 0, "offline_count": 0},
            {"device_type": "switch", "online_count": 0, "offline_count": 0},
            {"device_type": "server", "online_count": 0, "offline_count": 0},
        ],
        "total_alerts": 0,
        "alert_counts_per_device": [],
        "repeated_alert_devices": [],
        "latest_alerts": [],
    }


def test_analytics_aggregates_joins_and_latest_alerts(analytics_client):
    client, sessions = analytics_client
    first_time = datetime(2026, 12, 1, tzinfo=UTC)
    latest_time = datetime(2026, 12, 3, tzinfo=UTC)
    with sessions.begin() as session:
        session.add_all(
            [
                DeviceRow(
                    device_id="RTR-101",
                    name="Branch Router",
                    device_type="router",
                    ip_address="192.168.10.1",
                    status="online",
                ),
                DeviceRow(
                    device_id="SVR-201",
                    name="Core Server",
                    device_type="server",
                    ip_address="192.168.10.2",
                    status="offline",
                ),
                DeviceRow(
                    device_id="SW-301",
                    name="Access Switch",
                    device_type="switch",
                    ip_address="192.168.10.3",
                    status="online",
                ),
            ]
        )
        session.add_all(
            [
                AlertRow(
                    device_id="RTR-101",
                    message="First alert",
                    timestamp=first_time,
                ),
                AlertRow(
                    device_id="RTR-101",
                    message="Latest router alert",
                    timestamp=latest_time,
                ),
                AlertRow(
                    device_id="SVR-201",
                    message="Server alert",
                    timestamp=first_time,
                ),
            ]
        )

    response = client.get("/analytics/devices")

    assert response.status_code == 200
    analytics = response.json()
    assert (analytics["total_devices"], analytics["online_count"]) == (3, 2)
    assert analytics["offline_count"] == 1
    assert analytics["device_type_counts"] == [
        {"device_type": "router", "online_count": 1, "offline_count": 0},
        {"device_type": "switch", "online_count": 1, "offline_count": 0},
        {"device_type": "server", "online_count": 0, "offline_count": 1},
    ]
    assert analytics["total_alerts"] == 3
    assert analytics["alert_counts_per_device"] == [
        {"device_id": "RTR-101", "device_name": "Branch Router", "alert_count": 2},
        {"device_id": "SVR-201", "device_name": "Core Server", "alert_count": 1},
        {"device_id": "SW-301", "device_name": "Access Switch", "alert_count": 0},
    ]
    assert analytics["repeated_alert_devices"] == [
        {"device_id": "RTR-101", "device_name": "Branch Router", "alert_count": 2}
    ]
    assert [alert["message"] for alert in analytics["latest_alerts"]] == [
        "Latest router alert",
        "Server alert",
    ]
    assert analytics["latest_alerts"][0]["device_name"] == "Branch Router"
    assert analytics["latest_alerts"][0]["timestamp"].startswith("2026-12-03")
    assert response.headers["X-Request-ID"]
