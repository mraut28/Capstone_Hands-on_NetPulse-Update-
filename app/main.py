import re
import time
import traceback
from contextlib import asynccontextmanager
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from structlog.contextvars import bind_contextvars, clear_contextvars

from app.db.database import Base, engine
from app.logging_config import configure_logging, safe_device_id
from app.routes.devices import router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="NetPulse", description="A device-monitoring API.", lifespan=lifespan
)
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, error: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {"type": item["type"], "loc": item["loc"], "msg": item["msg"]}
                for item in error.errors()
            ]
        },
    )


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    clear_contextvars()
    started = time.perf_counter()
    provided_id = request.headers.get("X-Request-ID", "")
    request_id = (
        provided_id
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", provided_id)
        else uuid4().hex
    )
    request.state.request_id = request_id
    bind_contextvars(request_id=request_id)
    try:
        try:
            response = await call_next(request)
        except Exception as error:
            structlog.get_logger("netpulse.api").error(
                "request_failed",
                error_type=type(error).__name__,
                stack_trace=[
                    f"{frame.name}:{frame.lineno}"
                    for frame in traceback.extract_tb(error.__traceback__)
                ],
            )
            structlog.get_logger("netpulse.api").info(
                "request_completed",
                method=request.method,
                path=getattr(request.scope.get("route"), "path", request.url.path),
                status_code=500,
                duration_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            raise
        response.headers["X-Request-ID"] = request_id
        structlog.get_logger("netpulse.api").info(
            "request_completed",
            method=request.method,
            path=getattr(request.scope.get("route"), "path", request.url.path),
            status_code=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
        )
        return response
    finally:
        clear_contextvars()


@app.exception_handler(DeviceAlreadyExistsError)
async def device_already_exists_handler(
    request: Request, error: DeviceAlreadyExistsError
):
    structlog.get_logger("netpulse.api").warning(
        "device_request_failed",
        error_type=type(error).__name__,
        device_id=safe_device_id(error.args[0]),
    )
    return JSONResponse(status_code=409, content={"detail": "Device ID already exists"})


@app.exception_handler(DeviceNotFoundError)
async def device_not_found_handler(request: Request, error: DeviceNotFoundError):
    structlog.get_logger("netpulse.api").warning(
        "device_request_failed",
        error_type=type(error).__name__,
        device_id=safe_device_id(error.args[0]),
    )
    return JSONResponse(status_code=404, content={"detail": "Device not found"})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, error: Exception):
    return PlainTextResponse(
        "Internal Server Error",
        status_code=500,
        headers={"X-Request-ID": request.state.request_id},
    )
