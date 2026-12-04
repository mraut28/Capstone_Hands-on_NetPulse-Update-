import asyncio
from datetime import UTC

import pytest

from app.models import DeviceCreate
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)
from app.services.probe import simulate_device_probe


@pytest.fixture
def service():
    return DeviceService(InMemoryDeviceRepository())


@pytest.fixture
def device():
    return DeviceCreate(
        device_id="RTR-101",
        name="Branch Router",
        device_type="router",
        ip_address="192.168.10.1",
    )


def test_registration(service, device):
    registered = service.register(device)
    assert registered.device_id == "RTR-101"
    assert registered.status == "online"
    assert service.get(device.device_id) == registered
    assert service.list() == [registered]


def test_duplicate_registration(service, device):
    service.register(device)
    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_missing_device(service):
    with pytest.raises(DeviceNotFoundError):
        service.get("missing")
    with pytest.raises(DeviceNotFoundError):
        service.update_status("missing", "offline")


def test_initial_offline_registration_does_not_alert(service, device):
    service.register(device.model_copy(update={"status": "offline"}))
    assert service.list_alerts() == []


def test_offline_transition_alerts_once(service, device):
    service.register(device)
    assert service.update_status(device.device_id, "offline").status == "offline"
    alerts = service.list_alerts()
    assert len(alerts) == 1
    assert alerts[0].device_id == device.device_id
    assert "offline" in alerts[0].message
    assert alerts[0].timestamp.utcoffset() == UTC.utcoffset(None)
    service.update_status(device.device_id, "offline")
    assert len(service.list_alerts()) == 1
    service.update_status(device.device_id, "online")
    service.update_status(device.device_id, "offline")
    assert len(service.list_alerts()) == 2


def test_repository_returns_copies(service, device):
    registered = service.register(device)
    registered.name = "Changed"
    service.list()[0].status = "offline"
    assert service.get(device.device_id).name == "Branch Router"
    assert service.get(device.device_id).status == "online"
    service.update_status(device.device_id, "offline")
    service.list_alerts()[0].message = "Changed"
    assert service.list_alerts()[0].message != "Changed"


def test_async_probe_does_not_change_device(service, device):
    service.register(device)
    probe = asyncio.run(service.probe(device.device_id))
    assert probe.simulated is True
    assert probe.reachable is True
    assert service.get(device.device_id).status == "online"
    assert service.list_alerts() == []


def test_simulated_probe():
    assert asyncio.run(simulate_device_probe("RTR-101")) == {
        "device_id": "RTR-101",
        "reachable": True,
        "simulated": True,
    }


def test_summary_empty_and_populated(service, device):
    assert service.get_device_summary().model_dump() == {
        "total_devices": 0,
        "online_count": 0,
        "offline_count": 0,
        "device_types": [],
    }
    service.register(device)
    service.register(
        device.model_copy(update={"device_id": "SW-102", "device_type": "switch"})
    )
    service.register(device.model_copy(update={"device_id": "RTR-103"}))
    service.update_status("SW-102", "offline")
    assert service.get_device_summary().model_dump() == {
        "total_devices": 3,
        "online_count": 2,
        "offline_count": 1,
        "device_types": ["router", "switch"],
    }
    assert service.summary() == service.get_device_summary()


def test_fresh_in_memory_repository_starts_empty(service, device):
    service.register(device)
    service.update_status(device.device_id, "offline")
    fresh_service = DeviceService(InMemoryDeviceRepository())
    assert fresh_service.list() == []
    assert fresh_service.list_alerts() == []
