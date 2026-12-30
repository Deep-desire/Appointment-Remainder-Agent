# Appointment Reminder Agent: File Structure

Version 3.0, 30 December 2026. One repository, two main folders: `frontend` and `backend`.

## Top level

```
appointment-reminder-agent/
  frontend/          web app (React, TypeScript)
  backend/           API, voice agent, workers, all business logic
  infra/             Azure Bicep files
  docs/              PRODUCT.md, ARCHITECTURE.md, FILE_STRUCTURE.md
  .github/workflows/ build, test, deploy
  docker-compose.yml local run
  README.md
```

## Backend

```
backend/
  app/
    api/                 HTTP routes only, one file per resource
      appointments.py  calls.py  imports.py  knowledge.py
      sectors.py  slots.py  webhooks.py  media.py
    agent/               the voice call
      bot.py             builds the Pipecat pipeline
      flows/             greeting, identity, reminder, reschedule, cancel, questions
      tools.py           actions the model may request
      prompts/           instructions in Hindi and English
    telephony/           base.py  twilio.py  plivo.py
    speech/              stt.py  tts.py  fallback.py
    domain/              business rules, no web or vendor code
      appointments.py  scheduling.py  slots.py  outcomes.py  optout.py
    repositories/        all Cosmos DB access
    integrations/        google_calendar.py  file_import.py
    workers/             scheduler.py  dispatcher.py  sync.py
    schemas/             request and response models
    core/                config.py  auth.py  logging.py  secrets.py
    main.py              API entry point
  config/sectors/        hospital.yaml dental.yaml lab.yaml salon.yaml vehicle.yaml home.yaml
  tests/
    unit/  integration/  conversations/
  pyproject.toml
  Dockerfile             one image; the start command picks api, agent or a worker
  .env.example
```

## Frontend

```
frontend/
  src/
    app/                 routes, providers, layout shell
    features/            one folder per screen
      auth/  dashboard/  calendar/  appointments/  import/
      call-desk/  call-history/  knowledge/  scripts/  settings/
    components/          shared buttons, tables, dialogs, side navigation
    theme/               colours, fonts, spacing, sector accents
    api/                 typed client generated from the backend's OpenAPI
    hooks/  lib/  assets/
    main.tsx
  tests/
  package.json
  vite.config.ts
  .env.example
```

Inside a feature folder: `components/`, `hooks/`, `api.ts`, `types.ts`, `index.tsx`.

## Where does new code go?

| You are adding | Put it in |
|---|---|
| A screen | `frontend/src/features/<name>` |
| A reusable control | `frontend/src/components` |
| An endpoint | `backend/app/api`, with logic in `domain` |
| A calling or booking rule | `backend/app/domain` |
| A step in the conversation | `backend/app/agent/flows` |
| A new phone provider | `backend/app/telephony` |
| A database query | `backend/app/repositories` |
| A sector setting | `backend/config/sectors` |

## Rules

- Dependencies point inward: `api`, `agent` and `workers` use `domain`; `domain` imports none of them.
- `domain` defines what it needs from storage; `repositories` provides it.
- The frontend never talks to Cosmos DB or any vendor directly.
- Secrets are never committed; only `.env.example` is.
- Naming: Python `snake_case`; React components `PascalCase`; other frontend folders `kebab-case`.
- Every rule in `domain` has a unit test; every conversation path has a scripted test.
