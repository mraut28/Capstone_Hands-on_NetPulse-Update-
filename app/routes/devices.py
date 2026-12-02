from fastapi import APIRouter, Depends, status

from app.models import AlertResponse, DeviceCreate, DeviceResponse, DeviceSummary, ProbeResponse, StatusUpdate
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import DeviceService


router = APIRouter()
repository = InMemoryDeviceRepository()
service = DeviceService(repository)


def get_service() -> DeviceService:
    return service


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Device ID already exists"}},
)
async def register_device(device: DeviceCreate, device_service: DeviceService = Depends(get_service)):
    return device_service.register(device)


@router.get("/devices", response_model=list[DeviceResponse])
async def list_devices(device_service: DeviceService = Depends(get_service)):
    return device_service.list()


@router.get("/devices/summary", response_model=DeviceSummary)
async def device_summary(device_service: DeviceService = Depends(get_service)):
    return device_service.summary()


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
async def get_device(device_id: str, device_service: DeviceService = Depends(get_service)):
    return device_service.get(device_id)


@router.get(
    "/devices/{device_id}/probe",
    response_model=ProbeResponse,
    responses={404: {"description": "Device not found"}},
)
async def probe_device(device_id: str, device_service: DeviceService = Depends(get_service)):
    return await device_service.probe(device_id)


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
async def update_device_status(
    device_id: str, update: StatusUpdate, device_service: DeviceService = Depends(get_service)
):
    return device_service.update_status(device_id, update.status)


@router.get("/alerts", response_model=list[AlertResponse])
async def list_alerts(device_service: DeviceService = Depends(get_service)):
    return device_service.list_alerts()


@router.get("/health", response_model=dict[str, str])
async def health():
    return {"status": "ok"}