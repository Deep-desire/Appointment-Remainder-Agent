"""A call carried by Deepgram's Voice Agent: it listens, thinks and speaks; we hold the tools.

Protocol: https://developers.deepgram.com/docs/voice-agent
"""

import asyncio
import base64
import json
import logging
import time
from contextlib import AbstractAsyncContextManager
from typing import Any, Literal, NamedTuple, Protocol

from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect as open_socket
from websockets.exceptions import ConnectionClosed, WebSocketException

from app.agent.custom import AgentConversation
from app.core.azure_openai import chat_request
from app.core.config import Settings
from app.core.logging import WORDS

logger = logging.getLogger(__name__)
words = logging.getLogger(WORDS)

URL = "wss://agent.deepgram.com/v1/agent/converse"
CONNECT_ERRORS = (TimeoutError, OSError, WebSocketException)
FINISH_LIMIT = 12.0  # hang up even if the goodbye is never reported as spoken
# The longest the silence timer waits for a sentence to end, or for an answer to be ready.
BUSY_LIMIT = 30.0
CLOSING_WAIT = 4.0  # how long the agent has to say goodbye itself
FILLER_DELAY = 0.7  # a tool slower than this is announced, so the line is not silent

Audio = Literal["phone", "browser"]
_AUDIO: dict[str, dict[str, Any]] = {
    "phone": {
        "input": {"encoding": "mulaw", "sample_rate": 8000},
        "output": {"encoding": "mulaw", "sample_rate": 8000, "container": "none"},
    },
    "browser": {
        "input": {"encoding": "linear16", "sample_rate": 16000},
        "output": {"encoding": "linear16", "sample_rate": 24000, "container": "none"},
    },
}
_STILL_THERE = {"en-IN": "Are you still there?", "hi-IN": "क्या आप लाइन पर हैं?"}


_SLOTS = {
    "en-IN": "One moment please, I am checking the available slots.",
    "hi-IN": "एक क्षण, मैं उपलब्ध समय देख रहा हूँ।",
}
_DETAILS = {
    "en-IN": "One moment please, I am checking your appointment details.",
    "hi-IN": "एक क्षण, मैं आपकी अपॉइंटमेंट की जानकारी देख रहा हूँ।",
}
_FILLERS = {
    "check_time": _SLOTS,
    "find_free_times": _SLOTS,
    "book_appointment": _DETAILS,
    "confirm_appointment": _DETAILS,
    "cancel_appointment": _DETAILS,
    "reschedule_appointment": _DETAILS,
}


class Model(NamedTuple):
    """The chat model that thinks for every agent: our own Azure OpenAI deployment."""

    url: str
    key: str
    name: str


class VoiceError(Exception):
    """Deepgram could not be reached or gave up."""


class Socket(Protocol):
    async def send(self, data: str | bytes) -> None: ...

    async def recv(self) -> str | bytes: ...


class Line(Protocol):
    """The telephone, or the browser that stands in for it."""

    bytes_per_second: int
    silence: bytes  # one sample of nothing

    async def receive(self) -> bytes | str | None:
        """The caller's next audio or typed words, or None once they have gone."""
        ...

    async def play(self, audio: bytes) -> None: ...

    async def clear(self) -> None:
        """Drop audio that has not been played yet."""
        ...

    async def event(self, message: dict[str, Any]) -> None: ...


def own_model(settings: Settings) -> Model | None:
    """The deployment named in .env, or None if it is not filled in."""
    key = settings.azure_openai_api_key
    endpoint, deployment = settings.azure_openai_endpoint, settings.azure_openai_deployment
    if not (key and endpoint and deployment):
        return None
    version = settings.azure_openai_api_version or "2024-10-21"
    url, _ = chat_request(endpoint, deployment, version)
    return Model(url, key.get_secret_value(), deployment)


def connect(api_key: str) -> AbstractAsyncContextManager[Any]:
    headers = {"Authorization": f"Token {api_key}"}
    # The telephone line stays open while this closes, so it is not waited for long.
    return open_socket(URL, additional_headers=headers, close_timeout=1)


def _provider(llm: Model) -> dict[str, str]:
    provider = {"type": "open_ai", "model": llm.name}
    # These models refuse tools on chat completions unless reasoning is off.
    if llm.name.startswith(("gpt-5", "gpt-6")):
        provider["reasoning_mode"] = "none"
    return provider


def settings_message(talk: AgentConversation, audio: Audio, llm: Model) -> dict[str, Any]:
    agent = talk.agent
    speak: dict[str, Any] = {"type": "deepgram", "version": "v2", "model": agent.voice}
    if agent.speed != 1.0:
        speak["speed"] = agent.speed
    return {
        "type": "Settings",
        "audio": _AUDIO[audio],
        "agent": {
            "greeting": talk.greeting(),
            # "multi" follows callers who mix Hindi and English.
            "listen": {"provider": {"type": "deepgram", "model": "nova-3", "language": "multi"}},
            "think": {
                # Deepgram calls the deployment itself, so it is given the key.
                "provider": _provider(llm),
                "endpoint": {"url": llm.url, "headers": {"api-key": llm.key}},
                "prompt": talk.prompt(),
                "functions": talk.tools(),
            },
            "speak": {"provider": speak},
        },
    }


async def _message(socket: Socket) -> dict[str, Any]:
    raw = await socket.recv()
    return {} if isinstance(raw, bytes) else json.loads(raw)


async def _until(socket: Socket, wanted: str) -> None:
    while True:
        message = await _message(socket)
        if message.get("type") == wanted:
            return
        if message.get("type") == "Error":
            raise VoiceError(f"{message.get('code')}: {message.get('description')}")


class _Session:
    def __init__(
        self, socket: Socket, line: Line, talk: AgentConversation, activity: Any, tick: float
    ) -> None:
        self.socket = socket
        self.line = line
        self.talk = talk
        self.activity = activity
        self.tick = tick
        self.started = time.monotonic()
        self.quiet_from = self.started  # when the agent's audio ends, or the caller last spoke
        self.reminded = False
        self.hearing_until = 0.0  # the caller is in the middle of a sentence
        self.thinking_until = 0.0  # the caller is waiting for our answer
        self.working = False  # a tool is running
        self.backlog: list[str] = []  # what Deepgram said while it ran
        self.goodbye = ""
        self.closing_due: float | None = None  # say it ourselves if the agent has not
        self.answered = False  # the agent has spoken since the caller last did
        self.goodbye_heard = False
        self.finish_by: float | None = None
        self.tag = talk.call_id[:13]
        self.sent = self.received = 0  # bytes of audio to and from the caller

    async def send(self, **message: Any) -> None:
        await self.socket.send(json.dumps(message))

    async def say(self, text: str, behavior: str = "queue") -> None:
        await self.send(type="InjectAgentMessage", message=text, behavior=behavior)

    async def finish(self, text: str, why: str, behavior: str = "queue") -> None:
        logger.info("%s: saying goodbye because %s", self.tag, why)
        self.goodbye = text
        self.finish_by = time.monotonic() + FINISH_LIMIT
        await self.say(text, behavior)

    async def uplink(self) -> None:
        while (heard := await self.line.receive()) is not None:
            if isinstance(heard, str):
                await self.send(type="InjectUserMessage", content=heard)
                continue
            # Without barge-in the caller is not listened to while the agent is speaking.
            if not self.talk.agent.barge_in and time.monotonic() < self.quiet_from:
                heard = self.line.silence * len(heard)
            await self.socket.send(heard)
            self.received += len(heard)
        logger.info("%s: the caller's side of the audio closed", self.tag)

    async def downlink(self) -> None:
        while True:
            raw = self.backlog.pop(0) if self.backlog else await self.socket.recv()
            if isinstance(raw, bytes):
                await self.play(raw)
            elif await self.handle(json.loads(raw)):
                return

    async def play(self, audio: bytes) -> None:
        await self.line.play(audio)
        self.sent += len(audio)
        self.thinking_until = 0.0
        seconds = len(audio) / self.line.bytes_per_second
        self.quiet_from = max(time.monotonic(), self.quiet_from) + seconds

    async def while_playing(self, job: "asyncio.Task[str]") -> str:
        """Wait for a tool without leaving the caller in silence: audio still goes to the line.

        Everything else waits its turn, so the conversation does not move under the tool.
        """
        while not job.done():
            incoming = asyncio.ensure_future(self.socket.recv())
            await asyncio.wait({job, incoming}, return_when=asyncio.FIRST_COMPLETED)
            incoming.cancel()  # no effect if it has already arrived
            (raw,) = await asyncio.gather(incoming, return_exceptions=True)
            if isinstance(raw, bytes):
                await self.play(raw)
            elif isinstance(raw, str):
                self.backlog.append(raw)
            elif not isinstance(raw, asyncio.CancelledError):
                await job  # let a booking finish being written
                raise raw
        return job.result()

    async def handle(self, message: dict[str, Any]) -> bool:
        """True when the call is over."""
        kind = message.get("type")
        if kind == "UserStartedSpeaking":
            logger.info("%s: caller started speaking", self.tag)
            self.hearing_until = time.monotonic() + BUSY_LIMIT
            self.reminded = False
        elif kind == "AgentThinking":
            logger.info("%s: agent is thinking", self.tag)
        elif kind == "AgentStartedSpeaking":
            logger.info(
                "%s: agent started speaking (reply took %s s)",
                self.tag,
                message.get("total_latency", "?"),
            )
        elif kind == "AgentAudioDone":
            logger.info("%s: agent finished sending its reply", self.tag)
        if kind == "UserStartedSpeaking" and self.talk.agent.barge_in:
            await self.line.clear()
            self.quiet_from = time.monotonic()
        elif kind == "ConversationText":
            await self.text(str(message.get("role")), str(message.get("content")))
        elif kind == "FunctionCallRequest":
            for function in message.get("functions", []):
                if function.get("client_side"):
                    await self.tool(function)
        elif kind == "AgentAudioDone" and self.goodbye_heard:
            # Deepgram has sent it all; give the line time to play it.
            await asyncio.sleep(max(0.0, self.quiet_from - time.monotonic()))
            return True
        elif kind == "Error":
            raise VoiceError(f"{message.get('code')}: {message.get('description')}")
        elif kind in ("Warning", "InjectionRefused"):
            logger.warning("Voice agent %s: %s", kind, message.get("code", ""))
        return False

    async def text(self, role: str, content: str) -> None:
        self.activity()
        words.info("%s: %s: %s", self.tag, "Agent" if role == "assistant" else "Caller", content)
        await self.line.event({"type": "text", "role": role, "content": content})
        self.answered = role == "assistant"
        if self.closing_due is not None and role == "assistant":
            self.closing_due, self.goodbye_heard = None, True
        if role == "user":
            now = time.monotonic()
            self.hearing_until, self.thinking_until = 0.0, now + BUSY_LIMIT
            self.quiet_from = max(self.quiet_from, now)
            self.reminded = False
        if role == "assistant" and self.goodbye and content.strip() in self.goodbye:
            self.goodbye_heard = True
        urgent = await self.talk.heard(role, content)
        if urgent:
            logger.info("%s: the call must end now", self.tag)
            await self.line.clear()
            await self.finish(urgent, "of what the caller said", "interrupt")

    async def tool(self, function: dict[str, Any]) -> None:
        name = str(function.get("name"))
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except ValueError:
            arguments = {}
        was_over, done = self.talk.ended, len(self.talk.actions)
        logger.info("%s: agent asks to run %s", self.tag, name)
        words.info("%s: %s details: %s", self.tag, name, arguments)
        began = time.monotonic()
        self.working = True
        job = asyncio.create_task(
            self.talk.run_tool(name, arguments if isinstance(arguments, dict) else {})
        )
        filler = asyncio.create_task(self.fill(name, job))
        try:
            result = await self.while_playing(job)
        finally:
            filler.cancel()
            self.working = False
        logger.info("%s: %s done in %.1f s", self.tag, name, time.monotonic() - began)
        words.info("%s: %s answer: %s", self.tag, name, result)
        self.thinking_until = time.monotonic() + BUSY_LIMIT
        ending = self.talk.ended and not was_over
        if ending:
            result = f"{result} {self.wrap_up()}"
        await self.send(
            type="FunctionCallResponse", id=function.get("id"), name=name, content=result
        )
        for action in self.talk.actions[done:]:
            words.info("%s: %s", self.tag, action)
            await self.line.event({"type": "action", "text": action})

    async def fill(self, name: str, job: "asyncio.Task[str]") -> None:
        """Say what we are doing if a tool is slow. The model's own filler cannot be relied on."""
        await asyncio.sleep(FILLER_DELAY)
        if name in _FILLERS and not job.done():
            logger.info("%s: telling the caller to wait", self.tag)
            await self.say(_FILLERS[name][self.talk.language])

    def wrap_up(self) -> str:
        """The agent ends the call. Returns what it is told, so that goodbye is said once."""
        logger.info("%s: the conversation is complete", self.tag)
        now = time.monotonic()
        if self.answered:  # it has just said goodbye; only let that be heard
            self.finish_by = max(now, self.quiet_from) + 1.0
            self.goodbye_heard = True
            return "Say nothing more."
        self.closing_due = now + CLOSING_WAIT
        self.finish_by = now + FINISH_LIMIT
        return f'Say this once, and nothing more: "{self.talk.closing()}"'

    async def watch(self) -> None:
        """Silence, the longest a call may run, and a goodbye that never finishes."""
        agent = self.talk.agent
        while True:
            await asyncio.sleep(self.tick)
            now = time.monotonic()
            if self.closing_due is not None and now > self.closing_due:
                self.closing_due = None
                await self.finish(self.talk.closing(), "the agent did not say goodbye")
            elif self.finish_by is not None:
                if now > self.finish_by:
                    logger.info("%s: ending the call", self.tag)
                    return
            elif now - self.started > agent.max_minutes * 60:
                await self.finish(self.talk.closing(), "the call reached its longest time")
            elif self.working or now < max(self.hearing_until, self.thinking_until):
                continue
            elif now - self.quiet_from > (
                agent.final_wait_seconds if self.reminded else agent.silence_seconds
            ):
                if self.reminded:
                    await self.finish(self.talk.closing(), "the caller stayed silent")
                else:
                    logger.info(
                        "%s: nothing heard for %s s, asking if the caller is there",
                        self.tag,
                        agent.silence_seconds,
                    )
                    self.reminded = True
                    self.quiet_from = now
                    await self.say(agent.silence_message or _STILL_THERE[self.talk.language])


async def run_session(
    socket: Socket,
    line: Line,
    talk: AgentConversation,
    *,
    audio: Audio,
    llm: Model,
    activity: Any = lambda: None,
    tick: float = 0.5,
) -> None:
    """Carry one call until it is over or the caller has gone."""
    try:
        tag = talk.call_id[:13]
        await asyncio.wait_for(_until(socket, "Welcome"), 10)
        logger.info(
            "%s: Deepgram connected; listen nova-3, think %s, speak %s",
            tag,
            llm.name,
            talk.agent.voice,
        )
        await socket.send(json.dumps(settings_message(talk, audio, llm)))
        await asyncio.wait_for(_until(socket, "SettingsApplied"), 10)
        logger.info(
            "%s: agent is ready (asks after %s s of silence, ends %s s later)",
            tag,
            talk.agent.silence_seconds,
            talk.agent.final_wait_seconds,
        )
        session = _Session(socket, line, talk, activity, tick)
        tasks = [
            asyncio.create_task(part())
            for part in (session.uplink, session.downlink, session.watch)
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            # The browser sends and plays at different rates; this is for telephone calls.
            if audio == "phone":
                logger.info(
                    "%s: audio to the caller %.1f s, from the caller %.1f s",
                    tag,
                    session.sent / line.bytes_per_second,
                    session.received / line.bytes_per_second,
                )
        for task in done:
            task.result()  # passes on what went wrong
        logger.info("%s: Deepgram session closed", tag)
    except (TimeoutError, ConnectionClosed, WebSocketException, OSError) as error:
        raise VoiceError(type(error).__name__) from None


def phone_messages(provider: str, stream_id: str, audio: bytes | None) -> dict[str, Any]:
    """One message to the telephone company: audio to play, or None to drop what is waiting."""
    key, clear = ("streamId", "clearAudio") if provider == "plivo" else ("streamSid", "clear")
    if audio is None:
        return {"event": clear, key: stream_id}
    payload = base64.b64encode(audio).decode()
    if provider == "plivo":
        media = {"contentType": "audio/x-mulaw", "sampleRate": 8000, "payload": payload}
        return {"event": "playAudio", key: stream_id, "media": media}
    return {"event": "media", key: stream_id, "media": {"payload": payload}}


class PhoneLine:
    bytes_per_second = 8000
    silence = b"\xff"  # mulaw

    def __init__(self, websocket: WebSocket, provider: str, stream_id: str) -> None:
        self._websocket = websocket
        self._provider = provider
        self._stream = stream_id

    async def receive(self) -> bytes | None:
        try:
            while True:
                message = json.loads(await self._websocket.receive_text())
                if message.get("event") == "media":
                    return base64.b64decode(message["media"]["payload"])
                if message.get("event") == "stop":
                    return None
        except (WebSocketDisconnect, RuntimeError, ValueError, KeyError):
            return None

    async def _send(self, audio: bytes | None) -> None:
        await self._websocket.send_json(phone_messages(self._provider, self._stream, audio))

    async def play(self, audio: bytes) -> None:
        await self._send(audio)

    async def clear(self) -> None:
        await self._send(None)

    async def event(self, message: dict[str, Any]) -> None:
        pass  # nothing to show on a telephone


class BrowserLine:
    bytes_per_second = 48000  # 16-bit, 24 kHz
    silence = b"\x00"

    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def receive(self) -> bytes | str | None:
        try:
            while True:
                message = await self._websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return None
                if audio := message.get("bytes"):
                    return bytes(audio)
                sent = json.loads(message.get("text") or "{}")
                if sent.get("type") == "stop":
                    return None
                if sent.get("type") == "say" and str(sent.get("text", "")).strip():
                    return str(sent["text"])[:500]
        except (WebSocketDisconnect, RuntimeError, ValueError, AttributeError):
            return None

    async def play(self, audio: bytes) -> None:
        await self._websocket.send_bytes(audio)

    async def clear(self) -> None:
        await self._websocket.send_json({"type": "clear"})

    async def event(self, message: dict[str, Any]) -> None:
        await self._websocket.send_json(message)
