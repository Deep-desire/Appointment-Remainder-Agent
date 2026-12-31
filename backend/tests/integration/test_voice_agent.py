"""The link to Deepgram's Voice Agent, with a stand-in for Deepgram and for the telephone."""

import asyncio
import base64
import json
from typing import Any

import pytest

from app.agent import voice_agent
from app.domain.appointments import Status
from tests.conversations.test_custom_agent import AGENT, Call


class Deepgram:
    def __init__(self) -> None:
        self.inbox: asyncio.Queue[str | bytes] = asyncio.Queue()
        self.sent: list[Any] = []
        self.says(type="Welcome", request_id="r")
        self.says(type="SettingsApplied")

    def says(self, **message: Any) -> None:
        self.inbox.put_nowait(json.dumps(message))

    def hears(self, role: str, content: str) -> None:
        self.says(type="ConversationText", role=role, content=content)

    async def send(self, data: str | bytes) -> None:
        self.sent.append(data if isinstance(data, bytes) else json.loads(data))

    async def recv(self) -> str | bytes:
        return await self.inbox.get()

    def messages(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if isinstance(m, dict) and m["type"] == kind]


class Line:
    bytes_per_second = 8000
    silence = b"\xff"

    def __init__(self) -> None:
        self.inbox: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.played: list[bytes] = []
        self.cleared = 0
        self.events: list[dict[str, Any]] = []

    async def receive(self) -> bytes | None:
        return await self.inbox.get()

    async def play(self, audio: bytes) -> None:
        self.played.append(audio)

    async def clear(self) -> None:
        self.cleared += 1

    async def event(self, message: dict[str, Any]) -> None:
        self.events.append(message)


async def until(check: Any) -> None:
    for _ in range(300):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen")


LLM = voice_agent.Model("https://ai.example/openai/v1/chat/completions", "k" * 32, "my-deployment")


async def session(**agent: Any) -> tuple[Call, Deepgram, Line, asyncio.Task[None]]:
    call = await Call().start()
    call.talk.agent = AGENT.model_copy(update=agent)
    deepgram, line = Deepgram(), Line()
    running = asyncio.create_task(
        voice_agent.run_session(deepgram, line, call.talk, audio="phone", llm=LLM, tick=0.01)
    )
    await until(lambda: deepgram.messages("Settings"))
    return call, deepgram, line, running


async def test_the_agent_thinks_with_our_own_azure_deployment() -> None:
    _, deepgram, line, running = await session()
    think = deepgram.messages("Settings")[0]["agent"]["think"]
    # No temperature: the deployment may accept only its default.
    assert think["provider"] == {"type": "open_ai", "model": "my-deployment"}
    assert think["endpoint"] == {"url": LLM.url, "headers": {"api-key": LLM.key}}
    await stop(line, running)


async def stop(line: Line, running: "asyncio.Task[None]") -> None:
    line.inbox.put_nowait(None)
    await asyncio.wait_for(running, 3)


async def test_the_settings_carry_the_agent_and_telephone_audio() -> None:
    _, deepgram, line, running = await session()
    settings = deepgram.messages("Settings")[0]
    assert settings["audio"]["input"] == {"encoding": "mulaw", "sample_rate": 8000}
    assert settings["audio"]["output"] == {
        "encoding": "mulaw",
        "sample_rate": 8000,
        "container": "none",
    }
    agent = settings["agent"]
    assert "Test Person" in agent["greeting"]
    assert agent["speak"]["provider"]["model"] == "flux-rohan-en"
    assert "Teeth cleaning" not in agent["think"]["prompt"]
    functions = agent["think"]["functions"]
    assert "confirm_appointment" in [f["name"] for f in functions]
    assert all("endpoint" not in f for f in functions)  # our code runs them, not Deepgram
    await stop(line, running)


async def test_audio_goes_both_ways_and_speaking_over_the_agent_stops_it() -> None:
    _, deepgram, line, running = await session()
    line.inbox.put_nowait(b"caller")
    deepgram.inbox.put_nowait(b"agent")
    deepgram.says(type="UserStartedSpeaking")
    await until(lambda: line.cleared and b"caller" in deepgram.sent)
    assert line.played == [b"agent"]
    await stop(line, running)


def ask(deepgram: Deepgram, name: str, ident: str) -> None:
    function = {"id": ident, "name": name, "arguments": "{}", "client_side": True}
    deepgram.says(type="FunctionCallRequest", functions=[function])


async def test_a_booking_is_confirmed_through_the_tools() -> None:
    call, deepgram, line, running = await session()
    deepgram.hears("user", "yes speaking")
    ask(deepgram, "verify_customer", "1")
    ask(deepgram, "confirm_appointment", "2")
    deepgram.hears("assistant", "Shall I confirm it?")
    deepgram.hears("user", "yes please")
    ask(deepgram, "confirm_appointment", "3")
    await until(lambda: len(deepgram.messages("FunctionCallResponse")) == 3)
    answers = deepgram.messages("FunctionCallResponse")
    assert [a["id"] for a in answers] == ["1", "2", "3"]
    assert answers[2]["name"] == "confirm_appointment"
    assert await call.status() is Status.CONFIRMED
    assert {"type": "text", "role": "user", "content": "yes please"} in line.events
    await stop(line, running)


async def test_stop_calling_says_so_and_hangs_up() -> None:
    call, deepgram, _, running = await session()
    deepgram.hears("user", "stop calling me")
    await until(lambda: deepgram.messages("InjectAgentMessage"))
    line_said = deepgram.messages("InjectAgentMessage")[0]["message"]
    deepgram.hears("assistant", line_said)
    deepgram.says(type="AgentAudioDone")
    await asyncio.wait_for(running, 3)  # ends by itself
    assert call.talk.ended


async def test_silence_is_answered_once_and_then_the_call_ends() -> None:
    call, deepgram, _, running = await session(
        silence_seconds=0.05, final_wait_seconds=0.05, silence_message="Hello?"
    )
    await until(lambda: len(deepgram.messages("InjectAgentMessage")) == 2)
    first, last = (m["message"] for m in deepgram.messages("InjectAgentMessage"))
    assert first == "Hello?" and last == call.talk.closing()
    deepgram.hears("assistant", last)
    deepgram.says(type="AgentAudioDone")
    await asyncio.wait_for(running, 3)


async def test_an_error_from_deepgram_ends_the_session() -> None:
    _, deepgram, _, running = await session()
    deepgram.says(type="Error", code="FAILED_TO_THINK", description="no")
    with pytest.raises(voice_agent.VoiceError, match="FAILED_TO_THINK"):
        await asyncio.wait_for(running, 3)


def test_the_telephone_messages_match_each_provider() -> None:
    audio = base64.b64encode(b"x").decode()
    assert voice_agent.phone_messages("twilio", "s1", b"x") == {
        "event": "media",
        "streamSid": "s1",
        "media": {"payload": audio},
    }
    assert voice_agent.phone_messages("plivo", "s1", b"x") == {
        "event": "playAudio",
        "streamId": "s1",
        "media": {"contentType": "audio/x-mulaw", "sampleRate": 8000, "payload": audio},
    }
    assert voice_agent.phone_messages("twilio", "s1", None) == {"event": "clear", "streamSid": "s1"}
    assert voice_agent.phone_messages("plivo", "s1", None) == {
        "event": "clearAudio",
        "streamId": "s1",
    }


async def test_without_barge_in_the_caller_is_not_heard_while_the_agent_speaks() -> None:
    _, deepgram, line, running = await session(barge_in=False)
    deepgram.inbox.put_nowait(b"a" * 8000)  # a second of speech from the agent
    await until(lambda: line.played)
    line.inbox.put_nowait(b"over")
    await until(lambda: b"\xff" * 4 in deepgram.sent)
    assert b"over" not in deepgram.sent
    await stop(line, running)


async def test_typed_words_are_sent_as_the_callers() -> None:
    _, deepgram, line, running = await session()
    line.inbox.put_nowait("yes it is me")  # type: ignore[arg-type]
    await until(lambda: deepgram.messages("InjectUserMessage"))
    assert deepgram.messages("InjectUserMessage")[0]["content"] == "yes it is me"
    await stop(line, running)


def test_newer_models_are_asked_not_to_reason() -> None:
    """Without this Azure refuses the request, because the agent has tools."""
    newer = voice_agent.Model(LLM.url, LLM.key, "gpt-6-luna")
    assert voice_agent._provider(newer)["reasoning_mode"] == "none"
    assert "reasoning_mode" not in voice_agent._provider(LLM)
