# NetPulse

NetPulse is a small device-monitoring API using a local SQLite database. It does not ping real devices. Registered devices and alerts persist across server restarts in `netpulse.db` in the project root.

## Setup and start

From the project root, create and activate a Python virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --no-access-log
```

On Linux, Python cannot create a virtual environment in a path containing `:`. If the project path contains a colon, create it elsewhere instead, for example `python3 -m venv "$HOME/.virtualenvs/netpulse-capstone"`, then activate it with `source "$HOME/.virtualenvs/netpulse-capstone/bin/activate"`. Select that interpreter in VS Code as well.

Open http://127.0.0.1:8000/docs for Swagger UI, http://127.0.0.1:8000/openapi.json for the generated contract, and http://127.0.0.1:8000/health for the health check.

## Swagger walkthrough

In `/docs`, execute `POST /devices` with a device ID that does not already exist:

```json
{
  "device_id": "RTR-101",
  "name": "Branch Router",
  "device_type": "router",
  "ip_address": "192.168.10.1",
  "status": "online"
}
```

Expect 201. Execute `PATCH /devices/{device_id}/status` for `RTR-101` with `{"status": "offline"}` twice; each response is 200. `GET /alerts` gains exactly one alert. Registering `RTR-101` again returns 409. An initially offline device or a repeated offline update does not create an alert. Another online-to-offline transition creates another alert. `GET /devices/summary` counts devices, and `GET /devices/RTR-101/probe` returns a simulated result without changing stored data. Restarting Uvicorn does not clear the database. Use fresh IDs for another walkthrough; do not delete data you need.

## Device analytics and demo alerts

`GET /analytics/devices` returns device totals, online/offline counts by type, alert totals, alert counts for every device (including devices with no alerts), repeated-alert devices, and the latest alert per device. The React dashboard reads these values from the API.

Before adding demonstration rows, back up `netpulse.db`. From the project root, run `python -m scripts.seed_demo_alerts` to insert four idempotent alerts marked `[DEMO H7]`; run it again to verify no duplicates. Run `python -m scripts.seed_demo_alerts --cleanup` to remove only those marked demo alerts. Existing learner alerts and devices are left unchanged.

## Tests and architecture

Run `python -m pytest -q` from the project root with the environment activated. Database tests use temporary SQLite files, never the live database. Run `python -m examples.sqlite_crud_demo` to demonstrate create, read, update, and delete in a separate temporary database. There is no public delete endpoint.

Run `python -m examples.async_probe_demo` to compare sequential and concurrent simulated probes. Each probe waits 0.2 seconds without contacting a device.

The routes validate HTTP requests and centralized handlers translate service errors into HTTP responses. The service owns registration and transition rules; the repository maps devices and alerts to SQLite; the event function creates and saves offline alerts through the repository. A request-scoped session commits the status and alert together, or rolls both back on failure. The in-memory repository still implements the same protocol for isolated tests. All layers are packaged and deployed as one application, making this a modular monolith.

An `InMemoryDeviceRepository` starts empty for each new instance and loses its data on process restart. The running API uses SQLite instead, so its data survives restart.

FastAPI generates `/openapi.json` from route declarations, response codes, and Pydantic models, and uses that contract to render Swagger UI.

## Request validation

Device registration requires a nonempty ID, name, device type, and IPv4 address. Surrounding whitespace is removed from IDs, names, and IP addresses. IDs are limited to 64 ASCII letters, digits, underscores, and hyphens; names are limited to 100 characters and cannot contain control characters. Device type must be `router`, `switch`, or `server`, and status must be `online` or `offline` (default `online`). Extra fields, invalid types, and malformed values are rejected with HTTP 422. Validation errors describe the field and problem without echoing submitted values. Existing records remain readable even if they do not meet the new registration rules.

Duplicate IDs return HTTP 409, including concurrent registrations; missing devices return HTTP 404. Status changes and alerts are committed together, and invalid requests do not change stored data. This application does not currently have user accounts or password fields, so it does not implement password validation or authentication.

## Logs and request tracing

Application events are JSON objects with fields such as `event`, `level`, `timestamp`, `request_id`, and, for device events, `device_id`. A request ID identifies one HTTP request; a device ID identifies a stored device and may appear in many requests. The API accepts `X-Request-ID` values containing 1-64 ASCII letters, digits, underscores, or hyphens; otherwise it generates an ID. The response returns the accepted or generated ID.

For example, after registering a fresh `RTR-401`, run:

```bash
curl -i -X PATCH http://127.0.0.1:8000/devices/RTR-401/status \
  -H 'Content-Type: application/json' -H 'X-Request-ID: lab-trace-401' \
  -d '{"status":"offline"}'
```

Search the JSON logs for `lab-trace-401` to connect `device_status_changed`, `offline_alert_created`, and `request_completed`. INFO records describe normal operations, WARNING records describe handled domain errors, and ERROR records describe unexpected failures. Workflow events are emitted when changes are staged; a successful `request_completed` confirms the request transaction committed.

Do not log request bodies, credentials, personal data, connection URLs, or raw exception messages. The processor masks top-level fields named `password`, `token`, `api_key`, `authorization`, and `secret` case-insensitively; it is only a safety net and does not redact nested data. Unexpected-error logs include stack-frame names and line numbers without exception messages. The app does not log query strings; the recommended `--no-access-log` option also prevents Uvicorn's separate access log from recording them. Uvicorn may still report unhandled exception details, so exception messages must not contain secrets.

## Python runtime

Uvicorn is the ASGI server and FastAPI is the ASGI application. ASGI supports async endpoints such as the simulated probe, while the older WSGI interface is synchronous. Database-backed routes use synchronous handlers so FastAPI runs their SQLAlchemy work in a worker thread; the async probe also moves its synchronous lookup to a worker thread.