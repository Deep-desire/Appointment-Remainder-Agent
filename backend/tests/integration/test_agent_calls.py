"""Where custom agents are used: the browser test and real telephone calls."""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agent import voice_agent
from app.agent.conversation import Conversation
from app.agent.custom import AgentConversation
from app.core.config import load_settings
from app.main import create_app
from app.telephony.base import SimulatedTelephony
from tests.integration.test_agents import DRAFT, make
from tests.integration.test_api import Api
from tests.integration.test_voice_agent import Deepgram

NUMBER = "+919876543210"


class RealTelephone(SimulatedTelephony):
    real = True


@pytest.fixture
def client() -> TestClient:
    settings = load_settings(
        app_env="dev",
        mock_mode=True,
        deepgram_api_key="key",
        azure_openai_api_key="azure-key",
        azure_openai_endpoint="https://ai.example/openai/v1/responses",
        azure_openai_deployment="my-deployment",
        allowed_test_numbers=NUMBER,
    )
    return TestClient(create_app(settings))


@pytest.fixture
def deepgram(monkeypatch: pytest.MonkeyPatch) -> list[Deepgram]:
    """Each connection to Deepgram is a stand-in that greets and then ends on 'goodbye'."""
    made: list[Deepgram] = []

    @asynccontextmanager
    async def connect(key: str) -> AsyncIterator[Deepgram]:
        stand_in = Deepgram()
        made.append(stand_in)
        stand_in.hears("user", "stop calling me")
        sending = stand_in.send

        async def send(data: str | bytes) -> None:
            await sending(data)
            if isinstance(data, str) and '"InjectAgentMessage"' in data:
                stand_in.hears("assistant", json.loads(data)["message"])
                stand_in.says(type="AgentAudioDone")

        stand_in.send = send  # type: ignore[method-assign]
        yield stand_in

    monkeypatch.setattr(voice_agent, "connect", connect)
    return made


def token(api: Api) -> str:
    return api.auth["Authorization"].removeprefix("Bearer ")


def start(api: Api, **changes: Any) -> dict[str, Any]:
    return {"type": "start", "token": token(api), "sector": "dental", "agent": DRAFT, **changes}


def read(socket: Any) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    while not seen or seen[-1]["type"] not in ("end", "error"):
        message = socket.receive()
        if message.get("text"):
            seen.append(json.loads(message["text"]))
    return seen


def test_a_browser_test_talks_and_touches_nothing(
    client: TestClient, deepgram: list[Deepgram]
) -> None:
    api = Api(client)
    with client.websocket_connect("/agents/test") as socket:
        socket.send_json(start(api))
        seen = read(socket)
    assert {"type": "text", "role": "user", "content": "stop calling me"} in seen
    assert seen[-1] == {"type": "end"}
    settings = deepgram[0].messages("Settings")[0]
    assert settings["audio"]["input"] == {"encoding": "linear16", "sample_rate": 16000}
    assert api.get("/calls").json() == []
    assert not asyncio.run(client.app.state.data.store.list_items("calls"))  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"token": "nonsense"}, "Sign in"),
        ({"agent": {**DRAFT, "voice": "nope"}}, "voice"),
    ],
)
def test_a_browser_test_is_refused(
    client: TestClient, deepgram: list[Deepgram], changes: dict[str, Any], words: str
) -> None:
    api = Api(client)
    with client.websocket_connect("/agents/test") as socket:
        socket.send_json(start(api, **changes))
        assert words in read(socket)[-1]["message"]
    assert not deepgram


def test_only_an_admin_may_run_a_browser_test(client: TestClient, deepgram: list[Deepgram]) -> None:
    viewer = Api(client, "viewer")
    with client.websocket_connect("/agents/test") as socket:
        socket.send_json(start(viewer))
        assert "role" in read(socket)[-1]["message"]
    assert not deepgram


def test_a_browser_test_needs_the_deepgram_key() -> None:
    client = TestClient(create_app(load_settings(app_env="dev", mock_mode=True)))
    api = Api(client)
    with client.websocket_connect("/agents/test") as socket:
        socket.send_json(start(api))
        assert "DEEPGRAM_API_KEY" in read(socket)[-1]["message"]


def assign(api: Api, **changes: Any) -> None:
    agent = make(api, **changes)
    body = {"outgoing": agent["id"], "incoming": agent["id"]}
    assert api.send("PUT", "/agents/assignments", body).status_code == 200


async def test_the_chosen_agent_takes_real_calls_only(client: TestClient) -> None:
    api = Api(client)
    assign(api)
    center = client.app.state.calls  # type: ignore[attr-defined]
    typed = await center.receive(NUMBER, "dental")
    assert not isinstance(typed.conversation, AgentConversation)  # Call desk has no audio

    center.telephony = RealTelephone()
    real = await center.receive(NUMBER, "dental")
    assert isinstance(real.conversation, AgentConversation)


async def test_a_switched_off_agent_is_not_used(client: TestClient) -> None:
    api = Api(client)
    assign(api, status="inactive")
    center = client.app.state.calls  # type: ignore[attr-defined]
    center.telephony = RealTelephone()
    call = await center.receive(NUMBER, "dental")
    assert type(call.conversation).__name__ == "InboundConversation"
    assert isinstance(call.conversation, Conversation)


def test_a_telephone_call_is_carried_and_recorded(
    client: TestClient, deepgram: list[Deepgram]
) -> None:
    from app.api import media

    client.app.include_router(media.router)  # type: ignore[attr-defined]
    api = Api(client)
    assign(api)
    center = client.app.state.calls  # type: ignore[attr-defined]
    center.telephony = RealTelephone()
    call = asyncio.run(center.receive(NUMBER, "dental"))
    with client.websocket_connect(f"/media/{call.id}") as socket:
        parameters = {"token": call.media_token}
        socket.send_json(
            {
                "event": "start",
                "start": {"streamSid": "s", "callSid": "c", "customParameters": parameters},
            }
        )
        socket.send_json({"event": "media", "media": {"payload": base64.b64encode(b"x").decode()}})
        deadline = 200
        while center.live and deadline:
            deadline -= 1
            asyncio.run(asyncio.sleep(0.01))
    record = asyncio.run(client.app.state.data.store.list_items("calls"))[0]  # type: ignore[attr-defined]
    assert record["outcome"] == "opted_out" and record["direction"] == "incoming"
