from __future__ import annotations

import asyncio

import structlog

from app.events import create_offline_alert
from app.logging_config import safe_device_id
from app.models import (
    AlertResponse,
    DeviceAnalytics,
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceSummary,
    DeviceType,
    ProbeResponse,
)
from app.repositories.contracts import DeviceAlreadyExistsError, DeviceRepository
from app.services.probe import simulate_device_probe

DEFAULT_PAGE_SIZE = 20


class DeviceNotFoundError(Exception):
    pass


class DeviceService:
    def __init__(self, repository: DeviceRepository) -> None:
        self._repository = repository

    def register(self, device: DeviceCreate) -> DeviceResponse:
        if self._repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError(device.device_id)
        registered = self._repository.add_device(DeviceResponse(**device.model_dump()))
        structlog.get_logger("netpulse.service").info(
            "device_registered", device_id=safe_device_id(device.device_id)
        )
        return registered

    def list(
        self,
        status: DeviceStatus | None = None,
        device_type: DeviceType | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[DeviceResponse]:
        devices = sorted(
            self._repository.list_devices(), key=lambda device: device.device_id
        )
        if status is not None:
            devices = [device for device in devices if device.status == status]
        if device_type is not None:
            devices = [
                device for device in devices if device.device_type == device_type
            ]
        if search:
            term = search.casefold()
            devices = [
                device
                for device in devices
                if term in device.name.casefold()
                or term in device.device_id.casefold()
                or term in str(device.ip_address)
            ]
        if limit is None and offset is None:
            return devices
        start = offset or 0
        page_size = limit if limit is not None else DEFAULT_PAGE_SIZE
        return devices[start : start + page_size]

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
                "device_status_changed",
                device_id=safe_device_id(device_id),
                previous_status=previous.status,
                status=status,
            )
        if previous.status == "online" and status == "offline":
            create_offline_alert(self._repository, device_id)
        return device

    def list_alerts(self) -> list[AlertResponse]:
        return self._repository.list_alerts()

    def get_analytics(self) -> DeviceAnalytics:
        return self._repository.get_analytics()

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
