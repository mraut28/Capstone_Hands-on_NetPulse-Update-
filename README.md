# NetPulse

NetPulse is a small, in-memory device-monitoring API. It does not ping devices or use a database; data is lost when the server process restarts.

## Setup and start

From the project root, create and activate a Python virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

On Linux, Python cannot create a virtual environment in a path containing `:`. If the project path contains a colon, create it elsewhere instead, for example `python3 -m venv "$HOME/.virtualenvs/netpulse-capstone"`, then activate it with `source "$HOME/.virtualenvs/netpulse-capstone/bin/activate"`. Select that interpreter in VS Code as well.

Open http://127.0.0.1:8000/docs for Swagger UI, http://127.0.0.1:8000/openapi.json for the generated contract, and http://127.0.0.1:8000/health for the health check.

## Swagger walkthrough

Restart the server for a clean in-memory state. In `/docs`, execute `POST /devices` with:

```json
{
  "device_id": "RTR-101",
  "name": "Branch Router",
  "device_type": "router",
  "ip_address": "192.168.10.1",
  "status": "online"
}
```

Expect 201. Execute `PATCH /devices/{device_id}/status` for `RTR-101` with `{"status": "offline"}` twice; each response is 200. `GET /alerts` contains exactly one alert. Registering `RTR-101` again returns 409. An initially offline device or a repeated offline update does not create an alert. Another online-to-offline transition creates another alert.

## Tests and architecture

Run `python -m pytest -q` from the project root with the environment activated. Each service test creates its own repository.

The routes validate HTTP requests and translate service errors into HTTP responses. The service owns registration and transition rules; the repository owns in-memory device and alert storage; the event function creates and saves offline alerts through the repository. All layers are packaged and deployed as one application, making this a modular monolith.

A future database repository can implement the same repository methods and be injected into `DeviceService`, preserving its business rules. It must provide equivalent copy and persistence behavior. FastAPI generates `/openapi.json` from route declarations, response codes, and Pydantic models, and uses that contract to render Swagger UI.