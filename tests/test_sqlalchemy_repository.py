from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.models import AlertResponse, DeviceResponse
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def test_repository_persists_devices_and_alerts(sessions):
    device = DeviceResponse(
        device_id="RTR-101",
        name="Branch Router",
        device_type="router",
        ip_address="192.168.10.1",
    )
    alert = AlertResponse(
        device_id=device.device_id,
        message="Device went offline",
        timestamp=datetime.now(UTC),
    )
    with sessions.begin() as session:
        repository = SQLAlchemyDeviceRepository(session)
        repository.add_device(device)
        assert repository.get_device(device.device_id) == device
        assert repository.list_devices() == [device]
        assert repository.update_status(device.device_id, "offline").status == "offline"
        repository.save_alert(alert)
    with sessions() as session:
        repository = SQLAlchemyDeviceRepository(session)
        assert repository.get_device(device.device_id).status == "offline"
        assert repository.get_device("missing") is None
        assert repository.list_alerts() == [alert]
