# Appointment Reminder Agent

An AI agent that phones customers to confirm, reschedule or cancel appointments in Hindi and
English, with a web app for staff. See [docs/](docs/) for the product and design.

**Status:** domain (phase 2) done; API and web app (phases 4 and 6) partly done, in mock mode only.

- Working: development sign-in with roles, dashboard, calendar, bookings (add, edit, confirm, cancel,
  follow-up), and read-only knowledge base, scripts and settings,
  Google Calendar two-way sync.
- Not built: phone calls, scheduling, file import, call history, editing content and
  settings, Microsoft Entra sign-in.
- Data: kept in memory (lost on restart) unless `STORAGE=cosmos` is set in `backend/.env`, which
  saves bookings, customers and opt-outs in Cosmos DB. See below.

Sign in with any email, then choose **Load sample bookings** on the dashboard.

## Saving data in Cosmos DB

Create a database with the containers `appointments`, `customers` and `config` (partition key `/tenantId`),
then set `STORAGE=cosmos`, `COSMOS_ENDPOINT`, `COSMOS_KEY` and `COSMOS_DATABASE` in `backend/.env`
and restart the backend. The development login still works while `MOCK_MODE=true`.

To test the storage against the real account (it cleans up after itself):

```powershell
cd backend
$env:COSMOS_LIVE_TEST = "1"; python -m pytest tests/integration/test_storage.py
```

## Google Calendar

1. In Google Cloud Console: enable the **Google Calendar API**, and create an OAuth client of type
   *Web application* with the redirect address `http://localhost:8000/auth/google/callback`.
   While the consent screen is in *Testing*, add your account as a test user; Google then ends the
   sign-in after 7 days and you connect again.
2. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` and `APP_SECRET`
   (32+ characters) in `backend/.env`, and restart the backend.
3. Sign in as Admin, open **Import and sync**, choose **Connect Google Calendar**.

Timed events in your main calendar (from the last 7 days to the next 60) become bookings in the chosen sector.
The app reads `Phone: ...` and `With: <staff name>` from the event description. All-day events are
skipped, and no call is planned for a past one.

To send bookings made in the app to Google, tick the box on **Import and sync** (off by default).
Adds, time changes and cancellations are sent; renaming is not. If both sides moved the same
booking between checks, Google wins.

## Requirements

- Python 3.11 or newer
- Node.js 22.12 or newer
- Docker Desktop (only for the Docker Compose route)

## Run without Docker

Backend, in one terminal (PowerShell):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.lock
pip install --no-deps -e .
Copy-Item .env.example .env      # mock mode, no keys needed
uvicorn app.main:create_app --factory --reload --reload-dir app
```

`--reload-dir app` restarts the server only when application code changes, not for tests or
installed packages.

On macOS or Linux, use `source .venv/bin/activate` and `cp .env.example .env`.

Web app, in a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. The API's interactive documentation is at http://localhost:8000/docs.

## Run with Docker Compose

```
docker compose up --build
```

## Configuration

Backend variables are listed with comments in [backend/.env.example](backend/.env.example),
public frontend values in [frontend/.env.example](frontend/.env.example).

- `APP_ENV` is required (`dev`, `staging`, `production`).
- With `MOCK_MODE=false`, startup stops and names every missing variable.
- `MOCK_MODE=true` is refused when `APP_ENV=production`.

## Checks

```powershell
cd backend      # with the virtual environment active
ruff format --check . ; ruff check . ; mypy ; pytest

cd ..\frontend
npm run format:check ; npm run lint ; npm run typecheck ; npm test ; npm run build
```

## After changing the API

```powershell
cd backend ; python scripts/export_openapi.py
cd ..\frontend ; npm run api:types
```

## Changing backend dependencies

Edit `backend/pyproject.toml`, then from `backend/` (needs `pip install uv`):

```
uv pip compile pyproject.toml --universal --python-version 3.11 -o requirements.lock
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 -o requirements-dev.lock
```
