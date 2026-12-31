# AI agents: custom agent builder

Status: approved by the user on 2026-12-31.

## Intent

Staff write their own phone agents in the web app: what the agent is told to do, how it greets,
which voice and language it uses. The reference is the user's AI-Multi-Agent-Development project,
cut down to what an appointment reminder needs.

## Goals

- An "AI agents" menu item: list, create, edit, duplicate, delete, on/off.
- One page per agent: name, language (English or Hindi), voice, speaking speed, greeting,
  instructions, closing message, maximum call length, silence reminder.
- Placeholders in greeting and instructions: customer name, service, date, time, business.
- Test an agent by talking to it in the browser. No phone number needed.
- Choose which agent takes outgoing calls and which takes incoming calls.

## Non-goals

AI-written prompts, templates, document upload, call transfer, personality sliders, version
history, several organisations.

## Constraints

- Code, not the model, changes a booking. The model may only ask; the change happens only after
  the customer's own last words are a clear "yes".
- Browser tests never change real bookings.
- With no agent chosen, calls work as before.
- Vendor keys stay on the server. The browser talks only to our backend.
- Admins edit agents; other roles can read them.
- With a custom agent the model chooses the words and the order of the conversation. This relaxes
  "code controls the call steps" for these calls only (accepted by the user).

## Approaches

- **A (picked): Deepgram Voice Agent API.** It runs speech-to-text, the model and the voice, and
  follows the written instructions. Natural, matches the reference, no extra key. Less predictable.
- **B: keep the coded call flow** and use instructions only for off-script questions. Predictable,
  but the instructions barely matter.

## Build order

1. Agents section and browser test.
2. The chosen agent on real phone calls.

## Left to the builder

Screen layout within the existing style, storage shape, prompt assembly, wire protocol details
(from Deepgram's current documentation).
