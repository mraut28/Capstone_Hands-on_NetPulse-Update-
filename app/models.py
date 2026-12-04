import unicodedata
from datetime import datetime
from ipaddress import IPv4Address
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DeviceType = Literal["router", "switch", "server"]
DeviceStatus = Literal["online", "offline"]


class DeviceCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "device_id": "RTR-101",
                    "name": "Branch Router",
                    "device_type": "router",
                    "ip_address": "192.168.10.1",
                    "status": "online",
                }
            ]
        },
    )

    device_id: str = Field(
        strict=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    name: str = Field(strict=True, min_length=1, max_length=100)
    device_type: DeviceType
    ip_address: IPv4Address
    status: DeviceStatus = "online"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if any(unicodedata.category(character).startswith("C") for character in value):
            raise ValueError("Name must not contain control characters")
        return value

    @field_validator("ip_address", mode="before")
    @classmethod
    def validate_ip_input(cls, value):
        if not isinstance(value, (str, IPv4Address)):
            raise ValueError("IP address must be an IPv4 string")  # noqa: TRY004
        return value.strip() if isinstance(value, str) else value


class DeviceResponse(BaseModel):
    device_id: str
    name: str
    device_type: DeviceType
    ip_address: IPv4Address
    status: DeviceStatus = "online"


class StatusUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"status": "offline"}]}
    )

    status: DeviceStatus


class AlertResponse(BaseModel):
    device_id: str
    message: str
    timestamp: datetime


class DeviceSummary(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_types: list[DeviceType]


class DeviceTypeAnalytics(BaseModel):
    device_type: DeviceType
    online_count: int
    offline_count: int


class DeviceAlertCount(BaseModel):
    device_id: str
    device_name: str
    alert_count: int


class LatestAlert(BaseModel):
    alert_id: int
    device_id: str
    device_name: str
    message: str
    timestamp: datetime


class DeviceAnalytics(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_type_counts: list[DeviceTypeAnalytics]
    total_alerts: int
    alert_counts_per_device: list[DeviceAlertCount]
    repeated_alert_devices: list[DeviceAlertCount]
    latest_alerts: list[LatestAlert]


class ProbeResponse(BaseModel):
    device_id: str
    simulated: bool
    reachable: bool
