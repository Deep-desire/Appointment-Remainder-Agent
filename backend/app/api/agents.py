"""Custom agents and which of them takes outgoing and incoming calls."""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import ValidationError

from app.agent import voice_agent
from app.agent.custom import AgentConversation, PracticeBookings
from app.agent.intent import RulesUnderstanding
from app.api.deps import Data, get_data
from app.core.auth import Role, User, read_token, require
from app.domain.agent_presets import PRESETS
from app.domain.agents import (
    CAPABILITIES,
    MAX_AGENTS,
    MAX_VERSIONS,
    Agent,
    AgentBook,
    AgentDraft,
    PromptVersion,
)
from app.domain.appointments import Appointment, Customer
from app.domain.voices import VOICES
from app.schemas.api import AgentList, Assignments, PresetView, VoiceView

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agents"])
Store = Annotated[Data, Depends(get_data)]
Viewer = Depends(require(Role.VIEWER))
Admin = Annotated[User, Depends(require(Role.ADMIN))]


def _listing(request: Request, book: AgentBook) -> AgentList:
    settings = request.app.state.settings
    return AgentList(
        agents=list(book.agents),
        outgoing=book.outgoing,
        incoming=book.incoming,
        voices={
            language: [VoiceView(**v._asdict()) for v in voices]
            for language, voices in VOICES.items()
        },
        presets=[PresetView(id=p.id, title=p.title, agent=p.agent) for p in PRESETS],
        capabilities=list(CAPABILITIES),
        model=settings.azure_openai_deployment or "",
        ai_help=bool(
            settings.azure_openai_api_key
            and settings.azure_openai_endpoint
            and settings.azure_openai_deployment
        ),
    )


def _found(book: AgentBook, ident: str) -> Agent:
    agent = book.find(ident)
    if not agent:
        raise HTTPException(404, "There is no such agent.")
    return agent


async def _save(data: Data, book: AgentBook) -> None:
    await data.store.save_document("agents", book.model_dump(mode="json"))


@router.get("/agents", operation_id="listAgents", dependencies=[Viewer])
async def list_agents(request: Request, data: Store) -> AgentList:
    return _listing(request, await data.agents())


@router.post("/agents", operation_id="createAgent", status_code=201)
async def create_agent(body: AgentDraft, user: Admin, data: Store) -> Agent:
    book = await data.agents()
    if len(book.agents) >= MAX_AGENTS:
        raise HTTPException(422, f"You can have at most {MAX_AGENTS} agents.")
    agent = Agent(id="agent_" + uuid.uuid4().hex, **body.model_dump())
    await _save(data, book.model_copy(update={"agents": (*book.agents, agent)}))
    await data.record(user.email, f"Agent created: {agent.name}", agent.id)
    return agent


# Before /agents/{ident}, which would otherwise take "assignments" for an ID.
@router.put("/agents/assignments", operation_id="assignAgents")
async def assign(body: Assignments, request: Request, user: Admin, data: Store) -> AgentList:
    book = await data.agents()
    for ident in (body.outgoing, body.incoming):
        if ident:
            _found(book, ident)
    saved = book.model_copy(update={"outgoing": body.outgoing, "incoming": body.incoming})
    await _save(data, saved)
    await data.record(user.email, "Agents for calls changed")
    return _listing(request, saved)


@router.put("/agents/{ident}", operation_id="updateAgent")
async def update_agent(ident: str, body: AgentDraft, user: Admin, data: Store) -> Agent:
    book = await data.agents()
    before = _found(book, ident)
    history = before.history
    if before.instructions and before.instructions != body.instructions:
        earlier = PromptVersion(saved_at=datetime.now(UTC), instructions=before.instructions)
        history = (earlier, *history)[:MAX_VERSIONS]
    agent = Agent(id=ident, history=history, **body.model_dump())
    agents = tuple(agent if a.id == ident else a for a in book.agents)
    await _save(data, book.model_copy(update={"agents": agents}))
    await data.record(user.email, f"Agent changed: {agent.name}", ident)
    return agent


@router.delete("/agents/{ident}", operation_id="deleteAgent", status_code=204)
async def delete_agent(ident: str, user: Admin, data: Store) -> None:
    book = await data.agents()
    agent = _found(book, ident)
    changes = {
        "agents": tuple(a for a in book.agents if a.id != ident),
        "outgoing": None if book.outgoing == ident else book.outgoing,
        "incoming": None if book.incoming == ident else book.incoming,
    }
    await _save(data, book.model_copy(update=changes))
    await data.record(user.email, f"Agent deleted: {agent.name}", ident)


class _Refused(Exception):
    pass


def _admin(websocket: WebSocket, token: str) -> None:
    """A browser cannot put headers on a WebSocket, so the token comes in the first message."""
    entra = websocket.app.state.entra
    user = entra.user(token) if entra else read_token(token, websocket.app.state.secret)
    if not user:
        raise _Refused("Sign in to continue.")
    if user.role is not Role.ADMIN:
        raise _Refused("Your role does not allow this.")


async def _practice(websocket: WebSocket, start: dict[str, Any]) -> AgentConversation:
    """An invented customer and booking; nothing done in the conversation is saved."""
    data: Data = websocket.app.state.data
    await data.load()
    settings = websocket.app.state.settings
    sector = data.sectors.get(str(start.get("sector")))
    if not sector:
        raise _Refused("There is no such sector.")
    try:
        draft = AgentDraft.model_validate(start.get("agent"))
    except ValidationError as error:
        raise _Refused(str(error.errors(include_url=False)[0]["msg"])) from None

    zone = ZoneInfo(settings.default_timezone)
    tomorrow = datetime.now(zone).date() + timedelta(days=1)
    customer = Customer(
        id="practice", tenant_id=settings.tenant_id, name="Asha Sample", phone="+919000000000"
    )  # a made-up number, so that booking can be tried
    booking = Appointment(
        id="practice",
        tenant_id=settings.tenant_id,
        sector=sector.sector,
        customer_id=customer.id,
        staff_id="",
        service=sector.services[0].name,
        start_utc=datetime.combine(tomorrow, time(10), zone).astimezone(UTC),
        time_zone=settings.default_timezone,
        minutes=sector.services[0].minutes,
    )
    talk = AgentConversation(
        agent=Agent(id="practice", **draft.model_dump()),
        incoming=True,
        has_booking=True,
        call_id="practice",
        appointment=booking,
        customer=customer,
        sector=sector,
        bookings=PracticeBookings(booking, data.bookings),
        documents=[],
        agent_name=(await data.business()).agent_name,
        understanding=RulesUnderstanding(),
    )
    await talk.start()
    return talk


@router.websocket("/agents/test")
async def test_agent(websocket: WebSocket) -> None:
    """Talk to an agent from the browser, saved or not."""
    await websocket.accept()
    try:
        try:
            start = json.loads(await asyncio.wait_for(websocket.receive_text(), 10))
            _admin(websocket, str(start.get("token", "")))
            talk = await _practice(websocket, start)
            key = websocket.app.state.settings.deepgram_api_key
            if not key:
                raise _Refused("Set DEEPGRAM_API_KEY in backend/.env and restart the backend.")
            llm = voice_agent.own_model(websocket.app.state.settings)
            if not llm:
                raise _Refused("Set the AZURE_OPENAI_ settings in backend/.env and restart.")
            logger.info("%s: test conversation from the browser", talk.call_id[:13])
            async with voice_agent.connect(key.get_secret_value()) as socket:
                line = voice_agent.BrowserLine(websocket)
                await voice_agent.run_session(socket, line, talk, audio="browser", llm=llm)
            await websocket.send_json({"type": "end"})
        except _Refused as refused:
            await websocket.send_json({"type": "error", "message": str(refused)})
        except (voice_agent.VoiceError, *voice_agent.CONNECT_ERRORS) as error:
            logger.warning("Agent test failed: %s", error)
            message = f"Deepgram did not answer: {error}"
            await websocket.send_json({"type": "error", "message": message})
        await websocket.close()
    except (WebSocketDisconnect, RuntimeError, ValueError, TimeoutError, AttributeError):
        pass  # the browser went away, or sent something that was not a start message
