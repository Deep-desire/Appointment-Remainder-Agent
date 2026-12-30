# Implementation plan: what remains

Status on 30 December 2026. "You" means work only you can do; "Build" means code still to write.

## Done

- [x] Foundation: both apps, configuration checks, CI and Docker files (Docker and CI never run)
- [x] Domain rules: calling times, slot locks, outcomes, opt-out, six sector files
- [x] API and web app, mock mode: development sign-in, dashboard, calendar, bookings, follow-ups
- [x] Read-only knowledge base, scripts and settings

## Step 0. Protect the work

- [ ] **You:** create a private GitHub repository
- [ ] Build: `git init`, first commit, push, fix whatever CI reports
- [ ] **You:** start the Indian phone number registration with Plivo or Exotel, and get legal advice
      on automated calling and data protection. Both depend on other people, so start early.

## Step 1. Save data and finish the API

- [ ] **You:** decide whether to recreate Cosmos DB in Central India (it is in West US 2)
- [x] Build: Cosmos DB repositories, with booking and slot locks in one batch (bookings, customers,
      opt-outs; turned on with `STORAGE=cosmos`)
- [ ] Build: audit log, customer list, users
- [ ] Build: missing endpoints: reschedule, free slots, change sector settings, knowledge base
- [ ] Build: Microsoft Entra sign-in with Admin, Staff and Viewer roles
- [ ] **You:** register an app in Entra ID and list who gets which role

**Done when:** bookings survive a restart and staff sign in with work email.

## Step 2. Voice agent

- [ ] Build: call flow (identity, confirm, reschedule, cancel, questions) and the clear-"yes" check
- [ ] Build: wrong number, call back, opt-out, emergency, three misunderstandings, voicemail
- [ ] Build: answers from the knowledge base only; dates and times spoken in Hindi and English
- [ ] Build: text-only call simulator with scripted tests for every path
- [ ] Build: Pipecat with Deepgram, Cartesia, Azure OpenAI and Twilio; delay logged on every turn
- [ ] Build: single-use audio tokens, webhook signature checks, one command for a test call
- [ ] **You:** vendor keys, a public HTTPS tunnel, your number in `ALLOWED_TEST_NUMBERS`
- [ ] **You:** have a Hindi speaker review the scripts

**Done when:** a call to your phone confirms, reschedules and cancels, and the app shows the result.
The simulator and tests need no keys.

## Step 3. Automatic calling

- [ ] Build: scheduler, dispatcher and Service Bus queue
- [ ] Build: retries, calling hours, concurrent call limit, daily spend cap
- [ ] **You:** expected calls per day

**Done when:** due calls go out without anyone clicking.

## Step 4. Finish the web app

- [ ] Call desk: live calls, queue, live transcript, end call, stop queue, automatic calling on/off
- [ ] Call history with transcripts; "Call now" buttons
- [ ] Knowledge base: add and edit, upload documents, test an answer
- [ ] Scripts: edit, preview, listen, upload, download, restore
- [ ] Settings: sectors on/off, logo and colour, call rules, staff, agent voice, users
- [ ] Export bookings to Excel
- [ ] Accessibility and responsive check of every new screen

## Step 5. Google Calendar and file import

- [ ] Build: Excel, CSV and .ics upload with preview (past, duplicate, missing phone, bad date)
- [ ] Build: customer list that finds a phone number by email
- [x] Build: Google sign-in and incremental sync (main calendar)
- [x] Build: write-back of new, moved and cancelled bookings (a setting, off by default)
- [ ] Build: choosing a calendar, how often to check
- [ ] Build: move the Google token to Key Vault (now encrypted in the `config` container)
- [x] **You:** create a Google OAuth client, enable the Calendar API, add a test user

## Step 6. Deployment

- [ ] Build: Bicep for Container Apps, Static Web Apps, Cosmos DB, Service Bus, Key Vault
- [ ] Build: release pipeline for dev, staging and production; monitoring and alerts
- [ ] Build: Azure Speech as fallback; Plivo (or Exotel) connector
- [ ] **You:** Azure subscription access; confirm where Deepgram, Cartesia and the phone provider
      process data

## Step 7. Pilot

- [ ] Real phone tests: noise, interruptions, silence, voicemail, wrong person, weak network
- [ ] Reply starts in under 1.0 s typically and 1.8 s at the 95th percentile
- [ ] No booking changes without a clear "yes"; opted-out numbers are never called
- [ ] **You:** replace sample business names, addresses, FAQ answers and prices

## Still to decide

1. Expected calls per day.
2. Whether to record calls, and how long to keep transcripts.
3. Plivo, or does the client already use Exotel?
4. Target date and team size.

## Known weak points to fix on the way

- A refused new booking leaves an unused customer record behind (step 1).
- A retried edit is not recognised as the same request (step 1).
- No independent code review or security review has been done yet (before step 6).
