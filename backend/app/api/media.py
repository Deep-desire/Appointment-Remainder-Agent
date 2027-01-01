"""The audio stream of one call. It opens only with that call's single-use token."""

import asyncio
import contextlib
import hmac
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.agent import bot, voice_agent
from app.agent.custom import AgentConversation
from app.api.deps import Data
from app.workers.dispatcher import CallCenter, CallRefused

logger = logging.getLogger(__name__)
router = APIRouter()

START_SECONDS = 10


async def _start_message(websocket: WebSocket) -> dict[str, object]:
    """Twilio sends "connected", then "start", then audio."""
    for _ in range(2):
        message = json.loads(await websocket.receive_text())
        if message.get("event") == "start":
            start: dict[str, object] = message["start"]
            return start
    raise ValueError("no start message")


_BAD_START = (TimeoutError, ValueError, KeyError, AttributeError, WebSocketDisconnect)


@router.websocket("/media/{call_id}")
async def twilio_media(websocket: WebSocket, call_id: str) -> None:
    await websocket.accept()
    try:
        start = await asyncio.wait_for(_start_message(websocket), START_SECONDS)
        stream_sid, call_sid = str(start["streamSid"]), str(start["callSid"])
        parameters = start.get("customParameters")
        sent = str(parameters.get("token", "")) if isinstance(parameters, dict) else ""
    except _BAD_START:
        await websocket.close(1008)
        return
    await _talk(websocket, call_id, sent, stream_sid, call_sid, "twilio")


@router.websocket("/media/plivo/{call_id}/{token}")
async def plivo_media(websocket: WebSocket, call_id: str, token: str) -> None:
    """Plivo limits what can ride in its start message, so the token is in the address."""
    await websocket.accept()
    try:
        start = await asyncio.wait_for(_start_message(websocket), START_SECONDS)
        stream_sid, call_sid = str(start["streamId"]), str(start["callId"])
    except _BAD_START:
        await websocket.close(1008)
        return
    await _talk(websocket, call_id, token, stream_sid, call_sid, "plivo")


async def _talk(
    websocket: WebSocket,
    call_id: str,
    sent: str,
    stream_sid: str,
    call_sid: str,
    provider: str,
) -> None:
    center: CallCenter = websocket.app.state.calls
    call = center.live.get(call_id)
    expected = call.media_token if call else None
    if not call or not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
        logger.warning("%s: audio stream refused (unknown call or wrong token)", call_id[:13])
        await websocket.close(1008)
        return
    logger.info("%s: audio stream connected (%s)", call_id[:13], provider)
    call.media_token = None
    if isinstance(call.conversation, AgentConversation):
        line = voice_agent.PhoneLine(websocket, provider, stream_sid)
        await _carry(websocket, center, call_id, call.conversation, line)
        return

    data: Data = websocket.app.state.data
    business = await data.business()
    await bot.run_call(
        websocket,
        center=center,
        call_id=call_id,
        stream_sid=stream_sid,
        call_sid=call_sid,
        voice=bot.vendor_voice(websocket.app.state.settings),
        speed=business.voice_speed,
    )


async def _carry(
    websocket: WebSocket,
    center: CallCenter,
    call_id: str,
    talk: AgentConversation,
    line: voice_agent.PhoneLine,
) -> None:
    """A custom agent's call. However it stops, the call is closed and recorded."""
    settings = websocket.app.state.settings
    key = settings.deepgram_api_key
    llm = voice_agent.own_model(settings)
    try:
        if not llm:
            raise voice_agent.VoiceError("the AZURE_OPENAI_ settings are not filled in")
        logger.info("%s: connecting to Deepgram", call_id[:13])
        async with voice_agent.connect(key.get_secret_value() if key else "") as socket:
            await voice_agent.run_session(
                socket, line, talk, audio="phone", llm=llm, activity=lambda: center.touch(call_id)
            )
    except (voice_agent.VoiceError, *voice_agent.CONNECT_ERRORS) as error:
        logger.warning("Call %s: the voice agent failed: %s", call_id, error)
    finally:
        with contextlib.suppress(CallRefused):  # already closed
            # Shielded: the record must be saved even if the socket's task is being cancelled.
            await asyncio.shield(center.end(call_id))
