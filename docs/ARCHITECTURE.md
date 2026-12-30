# Appointment Reminder Agent: Architecture

Version 3.0, 30 December 2026. Single tenant. Companion files: PRODUCT.md and FILE_STRUCTURE.md.

## 1. Principles

1. All business logic lives in the backend. The frontend only shows and collects.
2. Code controls the call steps. The language model interprets and phrases.
3. Booking changes go through one domain service, whether made by a person or the agent.
4. Phone, speech and model providers sit behind adapters.
5. Build for one client, without blocking multi-tenant later.

## 2. Technology

| Area | Choice | Why |
|---|---|---|
| Voice framework | Pipecat (Python), with Pipecat Flows | Phone audio comes straight to our code; flows match our fixed call steps |
| Audio transport | Provider WebSocket streaming | No media or SIP server to run |
| Turn detection | Silero VAD and Smart Turn v3 | Open source, includes Hindi, runs on CPU |
| Phone, testing | Twilio Media Streams | You already own the number |
| Phone, production India | Plivo (Exotel as alternative) | Indian numbers; Pipecat includes both connectors |
| Speech to text | Deepgram Flux multilingual | Hindi, English and mixed speech |
| Text to speech | Cartesia Sonic | Hindi and Hinglish voices |
| Speech fallback | Azure Speech | Second provider; can use Azure credits |
| Language model | Azure OpenAI, small fast model | Speed matters more than size |
| Backend | Python, FastAPI | Same language as the agent |
| Frontend | React, TypeScript, Vite | Matches the mock-up screens |
| Database | Azure Cosmos DB for NoSQL | Your choice |
| Hosting | Azure Container Apps, Central India | Handles HTTPS and WebSockets; no UDP needed |
| Rust | Not used | Delay mainly comes from models and network |

### Why Pipecat and not LiveKit

| Need | Pipecat | LiveKit Agents |
|---|---|---|
| One outbound phone call, one customer | Provider connects to our WebSocket | Needs a LiveKit server and SIP service |
| Self-host on Azure Container Apps | Yes | Agent yes; self-hosted SIP needs UDP, so VMs or AKS |
| Indian providers | Plivo and Exotel connectors in the framework | Through SIP trunks |
| Noise removal, warm transfer, many people in a call | More work | Stronger, especially on LiveKit Cloud |

Both are open source and capable. This choice follows from fit, not from a proven speed difference: no trustworthy like-for-like phone benchmark was found.

**Reconsider LiveKit if** version 2 needs browser or video calls, several people in one call, live supervisor join, or if noise on real calls cannot be solved.

**Cost note:** Azure credits pay for Azure services. Deepgram, Cartesia and telephony are billed separately. Check free tiers before relying on them.

## 3. System overview

```mermaid
flowchart LR
  U[Staff browser] --> W[React web app]
  W --> A[FastAPI]
  A --> DB[(Cosmos DB)]
  S[Scheduler] --> DB
  S --> Q[Service Bus queue]
  Q --> D[Dispatcher]
  D -->|start call| P[Twilio or Plivo]
  P <--> C[Customer phone]
  P <-->|audio over WebSocket| AG[Pipecat agent]
  AG --> STT[Deepgram]
  AG --> LLM[Azure OpenAI]
  AG --> TTS[Cartesia]
  AG --> A
  A --> CAL[Google and Outlook calendars]
```

| Service | Responsibility |
|---|---|
| `web` | Screens only; no business rules |
| `api` | Login, roles, appointments, rules, content, imports, booking changes |
| `scheduler` | Works out which calls are due and queues them |
| `dispatcher` | Applies calling hours, opt-out and concurrency limits, then asks the provider to dial |
| `agent` | One Pipecat pipeline per call; changes bookings only through `api` |
| `sync` | Calendar import and write-back |

**Call pipeline:** phone audio in, VAD and turn detection, Deepgram, Flows state and model, Cartesia, phone audio out.

**Provider adapter:** one interface (`dial`, `hangup`, `transfer`, `detect_voicemail`) with a Twilio and a Plivo version, so changing provider does not touch call logic.

**Scaling:** keep at least one agent replica warm; scale on active calls; let running calls finish before a deployment replaces a replica.

Google Calendar is the only calendar in version 1.

## 4. One reminder call, step by step

```mermaid
sequenceDiagram
  participant S as Scheduler
  participant D as Dispatcher
  participant P as Phone provider
  participant C as Customer
  participant G as Agent
  participant A as API and domain
  participant DB as Cosmos DB
  S->>D: call due (queue)
  D->>A: check opt-out, hours, status
  D->>P: dial
  P->>C: ring
  C->>P: answer
  P->>G: open audio WebSocket
  G->>A: load booking
  G->>C: greeting and identity check
  C->>G: "move it to Friday"
  G->>A: find free slots
  G->>C: offer two slots, read back choice
  C->>G: "yes"
  G->>A: reschedule (idempotency key)
  A->>DB: booking and slot lock in one batch
  G->>C: closing
  G->>A: outcome, transcript, timings
  A->>A: update Google Calendar
```

## 5. Turn detection and interruptions

```mermaid
flowchart LR
  A[Caller audio] --> V[Silero VAD: speech or silence]
  V -->|pause heard| T[Smart Turn v3: finished or still thinking]
  T -->|finished| R[Agent replies]
  T -->|not finished| A
```

- **Silero VAD** is a small model that only detects whether someone is speaking.
- **Smart Turn v3** judges from the sound of the sentence whether the person has finished, so a pause such as "can you move it to... um" is not cut off.
- When the caller interrupts, the agent stops speaking. Short sounds such as "haan" or "ok" are not treated as interruptions.
- Compare with Deepgram Flux's own turn detection on Hindi calls and keep one as the authority.

## 6. Call states

```mermaid
stateDiagram-v2
  [*] --> Greeting
  Greeting --> Identity
  Identity --> Reminder: right person
  Identity --> End: wrong number or unavailable
  Reminder --> Confirm
  Reminder --> Reschedule
  Reminder --> Cancel
  Reschedule --> ReadBack: slot chosen
  ReadBack --> Questions: customer says yes
  ReadBack --> Reschedule: customer says no
  Confirm --> Questions
  Cancel --> Questions
  Questions --> End
  End --> [*]
```

From any state: opt-out, ask for a person, emergency (health sectors), voicemail, or repeated misunderstanding.

## 7. Rules the model cannot override

1. Code owns the state. The model reads intent and phrases answers.
2. No booking detail is shared before the identity check, where the sector requires it.
3. A move or cancellation is saved only after a clear "yes" to a read-back.
4. Answers come only from the approved knowledge base. Otherwise the agent says the team will call back.
5. No medical advice. An emergency gets a fixed message and a staff alert.
6. Opt-out blocks the phone number for all future bookings.
7. Staff choose the outcome when closing a follow-up. It is never set to confirmed automatically.

## 8. Agent tools and outcomes

`get_appointment`, `find_free_slots`, `confirm`, `reschedule`, `cancel`, `answer_from_kb`, `request_human`, `opt_out`, `end_call`.

Every write sends an idempotency key, so a retry cannot book twice.

**Outcomes:** `confirmed`, `rescheduled`, `cancelled`, `no_answer`, `voicemail`, `callback_needed`, `wrong_number`, `opted_out`, `failed`.

## 9. Speed

Delay targets are in PRODUCT.md, section 10.

- Stream speech to text, model output and voice; do not wait for full replies.
- Compare Smart Turn v3 with Deepgram Flux turn detection on Hindi calls. Use one as the authority.
- Let the customer interrupt, but ignore short "haan" and "ok" sounds as interruptions.
- Keep replies to one or two short sentences.
- Pre-generate fixed lines such as the greeting.
- Say dates and times as a person would, in the customer's language.
- Say a short filler only when a lookup is slow.
- Log the delay of each stage on every turn.
- Tell the customer it is an automated assistant.

## 10. Sector configuration

One engine, six configurations. No sector-specific code.

```yaml
sector: dental
person: patient
staff_label: Dentist
health: true              # identity check and emergency rule always on
lead_hours: 24
booking_hours: [10, 19]
calling_hours: [10, 19]
retries: { max: 3, wait_minutes: 60 }
languages: [hi-IN, en-IN]
scripts: { greeting: {hi: "", en: ""} }
services: []
faqs: []
```

Seed the six configurations from the mock-up, then write and review the Hindi scripts.

## 11. Data model

Single tenant: one database for this client, with no tenant screens or logic. Each record still carries `tenantId` with one fixed value and it is the partition key, because a partition key cannot be changed later without moving the data.

| Container | Documents | Notes |
|---|---|---|
| `config` | business, users, sector settings | |
| `appointments` | appointments, slot locks | Same container and partition, so both save in one transactional batch |
| `customers` | contact, language, consent, opt-out | |
| `calls` | attempts, outcome, transcript, timings | Retention period set by the client |
| `knowledge` | FAQs, documents, scripts | Versioned |
| `audit` | who changed what | Append only |

```json
{
  "id": "apt_01", "type": "appointment", "tenantId": "client1",
  "sector": "dental", "customerId": "cus_01", "staffId": "stf_02",
  "service": "Teeth cleaning", "startUtc": "2027-01-12T05:30:00Z",
  "timeZone": "Asia/Kolkata", "minutes": 30, "status": "pending",
  "source": "excel", "attempts": 0, "nextCallAtUtc": "2027-01-11T05:30:00Z"
}
```

Slot locks use a fixed ID per staff member and time block, so a second booking of the same slot fails. Update with ETags.

```mermaid
erDiagram
  CUSTOMER ||--o{ APPOINTMENT : has
  APPOINTMENT ||--o{ CALL : receives
  APPOINTMENT ||--o{ SLOT_LOCK : reserves
  STAFF ||--o{ APPOINTMENT : serves
  SECTOR ||--o{ KNOWLEDGE : owns
```

## 12. API

| Method and path | Purpose |
|---|---|
| `GET, POST /appointments` | List, create |
| `PATCH /appointments/{id}` | Edit |
| `POST /appointments/{id}/confirm`, `/reschedule`, `/cancel` | Status changes |
| `GET /slots` | Free times |
| `POST /imports` | Excel, CSV, .ics with preview |
| `POST /calls` | Call now |
| `GET /calls`, `GET /calls/{id}` | History and transcript |
| `GET, PUT /sectors/{sector}` | Rules and scripts |
| `GET, POST /knowledge` | FAQs and documents |
| `POST /webhooks/telephony` | Call events, signature checked |
| `WSS /media/{call_id}` | Call audio, single-use token |

Roles: Admin (everything), Staff (bookings and calls), Viewer (read only). Sign-in through Microsoft Entra ID.

## 13. Google Calendar

- OAuth sign-in by an admin; tokens stored in Key Vault.
- First import reads upcoming events; later checks fetch only changes using a sync token.
- The guest email finds the phone number in the customer list.
- A moved event resets the reminder; a deleted event cancels it.
- Write-back after confirm, move or cancel is a setting, off by default.
- Each event is linked by its ID so it is never imported twice.

## 14. Security and compliance

- Secrets in Key Vault; managed identity between Azure services.
- Encrypt in transit and at rest; no phone numbers or transcripts in application logs.
- Call recording is off until consent wording and retention are agreed.
- India: declare automated calling to the telecom provider, use the number series it assigns, respect calling hours and opt-out.
- Twilio calls to India show an international number, and its Asia edge locations are outside India. Use it only for testing with people who agreed.
- Phone audio from the public internet reaches our WebSocket, so verify provider signatures and use single-use tokens.
- A legal adviser should check data protection and telecom duties before real customers are called.

## 15. Reliability and monitoring

- Retry only when the call was not answered or failed before connecting.
- Timeouts on every provider; fail over speech to Azure Speech.
- If the model fails, apologise, end the call and create a follow-up task.
- Cap concurrent calls and daily spend.
- Voicemail: Twilio answering machine detection in testing; Pipecat `VoicemailDetector` for other providers.
- Human transfer: done through the provider's call control.
- Monitor in Application Insights through OpenTelemetry: answer rate, completion rate, delay, transfers, errors, cost per call.

## 16. Deployment

```mermaid
flowchart TB
  SWA[Azure Static Web Apps: frontend]
  SWA --> API
  subgraph Azure Central India
    subgraph Container Apps
      API[api]
      AG[agent]
      W[scheduler, dispatcher, sync]
    end
    SB[Service Bus]
    DB[(Cosmos DB)]
    KV[Key Vault]
    AI[Application Insights]
  end
```

Environments: dev, staging, production. Infrastructure is defined in Bicep and released through GitHub Actions. Deepgram, Cartesia and the phone provider are outside Azure; confirm where each processes data.

## 17. Testing

- Unit tests for every state change and calling rule.
- Text-based conversation tests in Hindi, English and mixed speech, run on every change.
- Real phone tests: noise, interruptions, silence, voicemail, wrong person, weak network.
- Release gate: no booking changed without a clear "yes"; delay targets met; opt-out honoured.

## 18. Starting code

| Repository | Use |
|---|---|
| [pipecat-ai/pipecat](https://github.com/pipecat-ai/pipecat) | The framework, including Flows |
| [Twilio outbound example](https://github.com/pipecat-ai/pipecat-examples/tree/main/twilio-chatbot/outbound) | Start here: first test call |
| [Plivo example](https://github.com/pipecat-ai/pipecat-examples/tree/main/plivo-chatbot) | Production phone connector |
| [Exotel example](https://github.com/pipecat-ai/pipecat-examples/tree/main/exotel-chatbot) | Alternative provider |
| [pipecat-ai/smart-turn](https://github.com/pipecat-ai/smart-turn) | Turn detection |

The code in these has not been reviewed for this project. Check licence, last update and current API before copying.

References: [Pipecat Twilio guide](https://docs.pipecat.ai/pipecat/telephony/twilio-websockets), [LiveKit self-hosting](https://docs.livekit.io/transport/self-hosting/), [Plivo India calling](https://plivo.com/docs/voice/concepts/india-calling).

## 19. Moving to multi-tenant later

Records already carry `tenantId`. Later work: tenant sign-up, per-tenant settings, secrets and phone numbers, enforced data isolation, usage limits and billing.

