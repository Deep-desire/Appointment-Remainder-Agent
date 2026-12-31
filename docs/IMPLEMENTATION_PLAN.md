# Implementation plan: status

Status on 30 December 2026. "You" means work only you can do; "Build" means code still to write.

A tick means built and tested on this machine. **"Stand-ins"** means tested only against fakes:
the real service has never been called.

## Done and working in mock mode

- [x] Custom AI agents on Deepgram Voice Agent: builder, browser test (tried with the real service),
      use on phone calls (**never tried on a real call**)
- [x] Foundation, domain rules, six sector files
- [x] All web screens: dashboard, calendar, appointments, import and sync, call desk, call history,
      settings; Excel export (the knowledge base and scripts screens were removed on 2026-12-31;
      their API remains)
- [x] Call logic in English and Hindi with the clear-"yes" rule and scripted tests
- [x] Scheduler, retries, calling hours, call limits (queue in memory, so one server only)
- [x] Cosmos DB storage (tested against the real account)
- [x] File import; customer list that finds a phone number by email
- [x] Google Calendar two-way sync (**stand-ins**: connect your account and check it)

## Built, not yet proven

- [x] Real calls: Twilio, Deepgram, Cartesia, Pipecat (**stand-ins**)
- [x] Plivo calls, incoming calls, Deepgram voices (**stand-ins**)
- [x] Azure OpenAI for answers the rules do not understand (**stand-ins**)
- [x] Microsoft Entra sign-in with Admin, Staff and Viewer roles (**stand-ins**)
- [x] Bicep, release pipeline (the Bicep compiles; **never deployed**)
- [ ] CI and Docker files have never run (no Docker on this machine, no GitHub repository)

## What you need to do

- [ ] Restart the backend, then try every screen
- [ ] Connect Google Calendar on **Import and sync**
- [ ] Get Twilio, Deepgram and Cartesia keys and a public HTTPS tunnel; make a test call (README)
- [ ] Register the Entra app and list who gets which role
- [ ] Have a Hindi speaker review the scripts and fixed lines
- [ ] Create a GitHub repository and push, then fix whatever CI reports
- [ ] Azure subscription; decide the Cosmos DB region (now West US 2, design says Central India)
- [ ] Start the Indian phone number registration and get legal advice on automated calling
- [ ] Replace sample business names, addresses, FAQ answers and prices

## Not built

- Service Bus queue (needed before running more than one server)
- Transfer of a live call to a person (the app records a call-back task instead)
- A spoken prompt when the customer stays silent
- Automatic fallback between speech providers; Exotel connector
- Application Insights metrics and alerts (logs go to Log Analytics)
- Call recording (off until consent and retention are agreed)
- Staff management screen; choosing which Google calendar and how often to check
- Google token in Key Vault (it is encrypted in the `config` container)

## Before going live

- [ ] Real phone tests: noise, interruptions, silence, voicemail, wrong person, weak network
- [ ] Reply starts in under 1.0 s typically and 1.8 s at the 95th percentile. Only the processing
      time is recorded so far, not the time the customer waits.
- [ ] Independent code review and security review

## Still to decide

1. Expected calls per day.
2. Whether to record calls, and how long to keep transcripts.
3. Plivo, or does the client already use Exotel?
4. Target date and team size.
