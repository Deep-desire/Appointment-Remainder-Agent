# Design: answer incoming calls when nobody picks up

Date: 31 December 2026. Status: approved and built; tested with stand-ins, **not yet with a real call**. Speech uses Deepgram
(there is no Cartesia key).

## Why

Customers who ring while the owner is busy should still be helped. (This reason is assumed; correct
it if wrong.) The product document lists inbound calls under "Later"; this brings them forward.

## What happens

1. A caller dials the business's Plivo number (Indian, +91).
2. Plivo rings the owner's mobile for 10 seconds.
3. The owner answers and presses 1 to accept: a normal call, and the agent stays out. The key press
   stops the mobile operator's voicemail from counting as an answer.
4. Otherwise the agent answers and says it is an automated assistant.
   - **Number matches a customer with an upcoming booking:** it checks who they are, then can
     confirm, move or cancel the booking, or answer questions. Changes still need a clear "yes".
     With several upcoming bookings it handles the nearest one.
   - **Anyone else, including a hidden number:** it answers from the knowledge base and records a
     call-back request. It does not create bookings.
5. The call appears in Call history, marked incoming. A call-back request is shown to the team.

Calls the owner answers are not recorded or listed.

## Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| Callers dial the Plivo number, which rings the mobile first | Reliable; callers must use that number | **Chosen** |
| Callers dial the mobile; the operator forwards unanswered calls | Keeps the known number; depends on the operator | Not chosen |

## Rules

- Calling hours limit outgoing calls only. Incoming calls are answered at any time.
- Outside production, the owner's mobile must be in `ALLOWED_TEST_NUMBERS`.
- "Stop calling me" on an incoming call opts the number out of outgoing calls.
- Every Plivo request is signature-checked. Each audio stream opens once, with its own token.
- The limit on calls at once also applies. Over it, the caller hears that the team will call back.

## Parts

- A Plivo connector for incoming **and outgoing** calls, chosen by a setting; Twilio stays.
  Outgoing is included so that reminders come from the same Indian number.
- New settings: `PHONE_PROVIDER`, `OWNER_PHONE_NUMBER`, `INBOUND_SECTOR` (which sector's wording
  and knowledge base incoming calls use), `RING_SECONDS` (default 10). `PLIVO_*` already exist.
- A conversation path for a caller who starts the call, in English and Hindi.
- Built test-first against stand-ins, then proved with real calls.

## Needed from the owner, and not verified

- The Plivo account must be in Plivo's **India data region**, with **KYC approved** for the number.
  Plivo states that Indian call audio must be handled on servers in India.
- Not confirmed from Plivo's pages: whether this number may stream audio to a server on the owner's
  computer through a tunnel, what caller ID the owner's mobile will show, and the rules for
  automated calls (TRAI number series). Ask Plivo support before going live.
