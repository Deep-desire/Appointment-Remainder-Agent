# Agent builder: eight steps

Status: requested by the user on 2026-12-31 from screenshots of the reference project
(AI-Multi-Agent-Development), "make it a product level application". Extends
`2026-12-31-ai-agents-design.md`.

## What it does

Steps: Basics, Role and knowledge, Voice and speech, Personality, Behaviour and safety, Prompt and
greeting, Test, Review and launch. Agents are draft, active or inactive; only an active agent takes
calls. The list has search, a status filter and templates.

## Approaches

- **Picked:** settings from steps 1-5 are added to the prompt on every call. "Write from steps 1-5"
  builds an editable instruction text with plain code; "Improve with AI" is optional.
- Rejected: the reference compiles one stored prompt with a language model and blocks activation
  until it is recompiled. It goes stale and needs a model just to save.

## Safety, unchanged

Code makes booking changes, after a question and a clear "yes". The three booking capabilities
switch their tools off in code, not only in the prompt. Fixed rules are never cut from a long prompt.

## Left out

Transfer to a human, SMS, orchestrator, workflow canvas, regression tester, Cartesia engine, test
phone call: none of them has anything behind it in this app yet.
