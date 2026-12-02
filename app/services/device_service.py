from __future__ import annotations

import asyncio

import structlog

from app.events import create_offline_alert
from app.logging_config import safe_device_id
from app.models import AlertResponse, DeviceCreate, DeviceResponse, DeviceStatus, DeviceSummary, ProbeResponse
from app.repositories.device_repository import DeviceRepository
from app.services.probe import simulate_device_probe


class DeviceAlreadyExistsError(Exception):
    pass


class DeviceNotFoundError(Exception):
    pass


class DeviceService:
    def __init__(self, repository: DeviceRepository) -> None:
        self._repository = repository

    def register(self, device: DeviceCreate) -> DeviceResponse:
        if self._repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError(device.device_id)
        registered = self._repository.add_device(DeviceResponse(**device.model_dump()))
        structlog.get_logger("netpulse.service").info("device_registered", device_id=safe_device_id(device.device_id))
        return registered

    def list(self) -> list[DeviceResponse]:
        return self._repository.list_devices()

    def get(self, device_id: str) -> DeviceResponse:
        device = self._repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError(device_id)
        return device

    def update_status(self, device_id: str, status: DeviceStatus) -> DeviceResponse:
        previous = self.get(device_id)
        device = self._repository.update_status(device_id, status)
        if previous.status != status:
            structlog.get_logger("netpulse.service").info(
                "device_status_changed", device_id=safe_device_id(device_id),
                previous_status=previous.status, status=status,
            )
        if previous.status == "online" and status == "offline":
            create_offline_alert(self._repository, device_id)
        return device

    def list_alerts(self) -> list[AlertResponse]:
        return self._repository.list_alerts()

    def summary(self) -> DeviceSummary:
        return self.get_device_summary()

    def get_device_summary(self) -> DeviceSummary:
        devices = self.list()
        online_count = sum(device.status == "online" for device in devices)
        return DeviceSummary(
            total_devices=len(devices),
            online_count=online_count,
            offline_count=len(devices) - online_count,
            device_types=sorted({device.device_type for device in devices}),
        )

    async def probe(self, device_id: str) -> ProbeResponse:
        await asyncio.to_thread(self.get, device_id)
        return ProbeResponse.model_validate(await simulate_device_probe(device_id))