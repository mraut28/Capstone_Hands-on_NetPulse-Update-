from app.models import (
    AlertResponse,
    DeviceAlertCount,
    DeviceAnalytics,
    DeviceResponse,
    DeviceStatus,
    DeviceTypeAnalytics,
    LatestAlert,
)
from app.repositories.contracts import DeviceAlreadyExistsError


class InMemoryDeviceRepository:
    def __init__(self) -> None:
        self._devices: dict[str, DeviceResponse] = {}
        self._alerts: list[AlertResponse] = []

    def add_device(self, device: DeviceResponse) -> DeviceResponse:
        if device.device_id in self._devices:
            raise DeviceAlreadyExistsError(device.device_id)
        self._devices[device.device_id] = device.model_copy(deep=True)
        return device.model_copy(deep=True)

    def list_devices(self) -> list[DeviceResponse]:
        return [device.model_copy(deep=True) for device in self._devices.values()]

    def get_device(self, device_id: str) -> DeviceResponse | None:
        device = self._devices.get(device_id)
        return device.model_copy(deep=True) if device else None

    def update_status(self, device_id: str, status: DeviceStatus) -> DeviceResponse:
        device = self._devices[device_id].model_copy(update={"status": status})
        self._devices[device_id] = device
        return device.model_copy(deep=True)

    def save_alert(self, alert: AlertResponse) -> None:
        self._alerts.append(alert.model_copy(deep=True))

    def list_alerts(self) -> list[AlertResponse]:
        return [alert.model_copy(deep=True) for alert in self._alerts]

    def get_analytics(self) -> DeviceAnalytics:
        devices = self.list_devices()
        device_by_id = {device.device_id: device for device in devices}
        alert_counts = {device.device_id: 0 for device in devices}
        for alert in self._alerts:
            if alert.device_id in alert_counts:
                alert_counts[alert.device_id] += 1

        device_type_counts = [
            DeviceTypeAnalytics(
                device_type=device_type,
                online_count=sum(
                    device.device_type == device_type and device.status == "online"
                    for device in devices
                ),
                offline_count=sum(
                    device.device_type == device_type and device.status == "offline"
                    for device in devices
                ),
            )
            for device_type in ("router", "switch", "server")
        ]
        latest_alerts = []
        for alert in sorted(
            self._alerts, key=lambda item: item.timestamp, reverse=True
        ):
            device = device_by_id.get(alert.device_id)
            if device is not None:
                latest_alerts.append(
                    LatestAlert(
                        alert_id=len(latest_alerts) + 1,
                        device_id=alert.device_id,
                        device_name=device.name,
                        message=alert.message,
                        timestamp=alert.timestamp,
                    )
                )
            if len(latest_alerts) == 10:
                break

        def alert_count_row(device_id: str, count: int) -> DeviceAlertCount:
            return DeviceAlertCount(
                device_id=device_id,
                device_name=device_by_id[device_id].name,
                alert_count=count,
            )

        return DeviceAnalytics(
            total_devices=len(devices),
            online_count=sum(device.status == "online" for device in devices),
            offline_count=sum(device.status == "offline" for device in devices),
            device_type_counts=device_type_counts,
            total_alerts=len(self._alerts),
            alert_counts_per_device=[
                alert_count_row(device_id, count)
                for device_id, count in sorted(alert_counts.items())
            ],
            repeated_alert_devices=[
                alert_count_row(device_id, count)
                for device_id, count in sorted(
                    alert_counts.items(), key=lambda item: (-item[1], item[0])
                )
                if count > 1
            ],
            latest_alerts=latest_alerts,
        )
