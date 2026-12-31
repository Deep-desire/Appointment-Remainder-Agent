# Appointment Reminder Agent

An AI agent that phones customers to confirm, reschedule or cancel appointments in Hindi and
English, with a web app for staff. See [docs/](docs/) for the product and design.

**Status:** all screens and the call logic work in mock mode. Real phone calls, Microsoft sign-in and
Azure deployment are written and tested with stand-ins, **but have never run against the real
services**. [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) lists what is left.

- Dashboard, calendar, bookings, follow-ups, Excel export.
- Call desk and call history: in mock mode you type the customer's words.
- Automatic calling (off until switched on), retries, calling hours, call limits.
- Editing of sector rules, agent name and branding.
- **AI agents:** write your own agent (instructions, greeting, voice), talk to it in the browser,
  and choose it for outgoing or incoming phone calls. See below.
- File import (.xlsx, .csv, .ics) and Google Calendar two-way sync.
- Data is kept in memory (lost on restart) unless `STORAGE=cosmos` is set in `backend/.env`.

Sign in with any email, then choose **Load sample bookings** on the dashboard.

## Custom AI agents

Open **AI agents** and create one from a template or from scratch. The builder has eight steps:
basics, role and knowledge, voice and speech, personality, behaviour and safety, prompt and
greeting, test, and review. An agent is a draft until you activate it.

- **Test** talks to the agent with your microphone or by typing, with an invented customer. Nothing
  is saved. It needs `DEEPGRAM_API_KEY`.
- **Quick AI creator** and **Improve with AI** appear when the `AZURE_OPENAI_` settings are filled
  in. Either form of endpoint works.
- Testing, voice previews and AI help contact the real services even with `MOCK_MODE=true`, and
  are billed to your accounts.
- Choose an active agent under **Who takes the calls** to use it on real phone calls
  (`VOICE=real`). Otherwise calls use the standard script, as does the typed test in Call desk.

Every agent thinks with your Azure OpenAI deployment (`AZURE_OPENAI_DEPLOYMENT`). Deepgram calls it
directly, so **your Azure key is sent to Deepgram** with each test and call.

A custom agent is run by Deepgram's Voice Agent. The model chooses the words. It cannot change a
booking itself: the backend makes the change only after it was asked for, a question followed, and
the customer's next words were a clear "yes". The backend does not check the wording of that
question. The confirm, reschedule and cancel capabilities switch those actions off in code.

Not included: transfer to a human, SMS follow-up and a test call to your phone.

## Phone numbers and incoming calls

**Settings → Phone numbers and incoming calls** (admin). For each number you choose the business
callers reach, a person to ring first, whether the agent answers when nobody does, which AI agent
answers, and whether outgoing calls show this number. You also set how long an outgoing call rings.

- The provider's keys stay in `.env` (`PHONE_PROVIDER=plivo`, `PLIVO_AUTH_ID`,
  `PLIVO_AUTH_TOKEN`). They are never stored in the database or sent to the page.
- Receiving calls needs `VOICE=real` and a public https `PUBLIC_BASE_URL`. Incoming calls work
  with Plivo only.
- **Connect incoming calls** moves the number to this app in your Plivo account, after asking. The
  application it used before is left unchanged, so you can point the number back in Plivo.
- Outside production a person rung first must be in `ALLOWED_TEST_NUMBERS`.
- A called number that is not in Settings follows `OWNER_PHONE_NUMBER`, `RING_SECONDS` and
  `INBOUND_SECTOR`.

## Try a call without a phone

Open a booking and choose **Call now**. In **Call desk**, type what the customer says, for example
`yes`, `I want to change the time`, `the first one`, `yes`, `no thank you`.

## Saving data in Cosmos DB

Create a database with the containers `config`, `appointments`, `customers`, `calls`, `knowledge` and
`audit` (partition key `/tenantId`),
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

## Real phone calls

Needs Twilio (or Plivo, below) and Deepgram accounts, and a public HTTPS address that reaches port 8000
(a tunnel such as ngrok or Cloudflare Tunnel). In `backend/.env`:

```
VOICE=real
PUBLIC_BASE_URL=https://your-tunnel-address
ALLOWED_TEST_NUMBERS=+91XXXXXXXXXX
TWILIO_ACCOUNT_SID=...      TWILIO_AUTH_TOKEN=...      TWILIO_PHONE_NUMBER=...
DEEPGRAM_API_KEY=...
```

(one variable per line). `AZURE_OPENAI_*` is optional: it is asked only when the keyword rules do
not understand an answer. Restart the backend, then:

```powershell
cd backend
python scripts/test_call.py            # lists bookings
python scripts/test_call.py <id>       # rings that booking
```

- Outside production only numbers in `ALLOWED_TEST_NUMBERS` can be dialled, and calling hours apply.
- While the public address is set, the development login works only from `localhost`, so the
  tunnel does not open the app to the internet.
- Twilio trial accounts can only call numbers you have verified with Twilio.

## Plivo, and answering incoming calls

A caller dials your Plivo number; your mobile rings for 10 seconds; press 1 to take the call,
otherwise the agent answers. In `backend/.env`, with `PLIVO_*` and `DEEPGRAM_API_KEY` filled in:

```
VOICE=real
PHONE_PROVIDER=plivo
PUBLIC_BASE_URL=https://your-tunnel-address
OWNER_PHONE_NUMBER=+91XXXXXXXXXX
ALLOWED_TEST_NUMBERS=+91XXXXXXXXXX
INBOUND_SECTOR=dental
```

Restart the backend, then from `backend/`:

```powershell
python scripts/setup_plivo.py            # shows where the number's calls go now
python scripts/setup_plivo.py --apply    # sends them to this app
```

Outgoing reminders then use Plivo too. The agent speaks with Deepgram voices.

## Work-email sign-in

Register the app in Microsoft Entra (steps in [infra/README.md](infra/README.md)), then set
`SIGN_IN=entra`, `ENTRA_TENANT_ID` and `ENTRA_CLIENT_ID`.

## Deploying

See [infra/README.md](infra/README.md).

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
