import structlog
from fastapi import APIRouter, Depends, Query, status

from app.db.database import get_session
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
    StatusUpdate,
)
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService

router = APIRouter()


def get_service(session=Depends(get_session, scope="function")) -> DeviceService:
    return DeviceService(SQLAlchemyDeviceRepository(session))


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Device ID already exists"}},
)
def register_device(
    device: DeviceCreate,
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    structlog.get_logger("netpulse.routes").info(
        "device_registration_requested", device_id=safe_device_id(device.device_id)
    )
    return device_service.register(device)


@router.get("/devices", response_model=list[DeviceResponse])
def list_devices(
    status_filter: DeviceStatus | None = Query(None, alias="status"),
    device_type: DeviceType | None = None,
    search: str | None = Query(None, max_length=100),
    limit: int | None = Query(None, ge=1, le=100),
    offset: int | None = Query(None, ge=0),
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return device_service.list(status_filter, device_type, search, limit, offset)


@router.get("/devices/summary", response_model=DeviceSummary)
def device_summary(
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return device_service.summary()


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
def get_device(
    device_id: str,
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return device_service.get(device_id)


@router.get(
    "/devices/{device_id}/probe",
    response_model=ProbeResponse,
    responses={404: {"description": "Device not found"}},
)
async def probe_device(
    device_id: str,
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return await device_service.probe(device_id)


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
def update_device_status(
    device_id: str,
    update: StatusUpdate,
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return device_service.update_status(device_id, update.status)


@router.get("/alerts", response_model=list[AlertResponse])
def list_alerts(device_service: DeviceService = Depends(get_service, scope="function")):
    return device_service.list_alerts()


@router.get("/analytics/devices", response_model=DeviceAnalytics)
def device_analytics(
    device_service: DeviceService = Depends(get_service, scope="function"),
):
    return device_service.get_analytics()


@router.get("/health", response_model=dict[str, str])
async def health():
    return {"status": "ok"}
