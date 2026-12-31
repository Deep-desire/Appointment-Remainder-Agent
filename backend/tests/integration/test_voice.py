"""Real-phone plumbing, with stand-ins for Twilio, speech services and the model.

No telephone rings and no vendor is contacted.
"""

import json
import time
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient
from pipecat.frames.frames import Frame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.twilio import TwilioFrameSerializer
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app.agent import bot
from app.agent.intent import Intent
from app.agent.model import azure_assist
from app.core.config import ConfigError, load_settings
from app.main import create_app
from app.telephony.twilio import TwilioTelephony
from tests.integration.test_api import Api

PUBLIC = "https://voice.example.test"
NUMBER = "+919876543210"
AUTH_TOKEN = "t" * 32
NOW = datetime(2027, 1, 4, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))  # a Monday
VOICE: dict[str, Any] = {
    "app_env": "dev",
    "mock_mode": True,
    "voice": "real",
    "public_base_url": PUBLIC,
    "allowed_test_numbers": NUMBER,
    "twilio_account_sid": "AC" + "0" * 32,
    "twilio_auth_token": AUTH_TOKEN,
    "twilio_phone_number": "+15550000000",
    "deepgram_api_key": "deepgram-key",
    "cartesia_api_key": "cartesia-key",
    "cartesia_voice_id_hi": "voice-hi",
    "cartesia_voice_id_en": "voice-en",
}


class FakeCalls:
    def __init__(self) -> None:
        self.made: list[dict[str, Any]] = []
        self.ended: list[tuple[str, str]] = []

    def create(self, **kwargs: Any) -> Any:
        self.made.append(kwargs)
        return SimpleNamespace(sid="CA123")

    def __call__(self, sid: str) -> Any:
        return SimpleNamespace(update=lambda status: self.ended.append((sid, status)))


class Phone:
    """The app with real telephony, reached the way a tunnel would reach it."""

    def __init__(self) -> None:
        self.app = create_app(load_settings(**VOICE))
        self.twilio = FakeCalls()
        center = self.app.state.calls
        center.telephony = TwilioTelephony(
            SimpleNamespace(calls=self.twilio), "+15550000000", PUBLIC
        )
        center._clock = lambda: NOW
        self.client = TestClient(self.app, base_url="http://localhost:8000")
        self.api = Api(self.client)

    def dial(self, **booking: Any) -> str:
        booked = self.api.book(start="2027-01-05T14:00", **booking).json()
        reply = self.api.send("POST", "/calls", {"appointment_id": booked["id"]})
        assert reply.status_code == 201, reply.text
        return str(reply.json()["id"])

    def hook(self, path: str, form: dict[str, str], signature: str | None = None) -> Any:
        signature = signature or RequestValidator(AUTH_TOKEN).compute_signature(PUBLIC + path, form)
        return self.client.post(path, data=form, headers={"X-Twilio-Signature": signature})

    def booking(self) -> Any:
        return self.api.get("/appointments?sector=dental").json()[0]

    def history(self) -> Any:
        return self.api.get("/calls").json()


@pytest.fixture
def phone() -> Phone:
    return Phone()


def test_real_voice_needs_its_keys_and_a_public_https_address() -> None:
    with pytest.raises(ConfigError) as caught:
        load_settings(app_env="dev", mock_mode=True, voice="real")
    for name in ("PUBLIC_BASE_URL", "TWILIO_AUTH_TOKEN", "DEEPGRAM_API_KEY"):
        assert name in str(caught.value)


def test_the_development_login_is_refused_through_a_tunnel(phone: Phone) -> None:
    body = {"email": "a@example.com", "role": "admin"}
    outside = TestClient(phone.app, base_url=PUBLIC)
    assert outside.post("/auth/dev-login", json=body).status_code == 404
    forwarded = {"X-Forwarded-For": "203.0.113.9"}
    assert phone.client.post("/auth/dev-login", json=body, headers=forwarded).status_code == 404
    assert phone.client.post("/auth/dev-login", json=body).status_code == 200


def test_a_call_is_placed_through_twilio(phone: Phone) -> None:
    ident = phone.dial()
    (made,) = phone.twilio.made
    assert made["to"] == NUMBER and made["from_"] == "+15550000000"
    assert made["url"] == f"{PUBLIC}/webhooks/twilio/voice/{ident}"
    assert made["status_callback"] == f"{PUBLIC}/webhooks/twilio/status/{ident}"
    assert made["machine_detection"] == "Enable"


def test_only_test_numbers_are_dialled_outside_production(phone: Phone) -> None:
    booked = phone.api.book(start="2027-01-05T14:00", phone="+919000000009").json()
    reply = phone.api.send("POST", "/calls", {"appointment_id": booked["id"]})
    assert reply.status_code == 409 and "ALLOWED_TEST_NUMBERS" in reply.json()["detail"]
    assert phone.twilio.made == []


def test_an_unsigned_webhook_is_refused(phone: Phone) -> None:
    ident = phone.dial()
    path = f"/webhooks/twilio/voice/{ident}"
    assert phone.hook(path, {"CallSid": "CA123"}, signature="forged").status_code == 403
    status = f"/webhooks/twilio/status/{ident}"
    assert phone.hook(status, {"CallStatus": "no-answer"}, signature="forged").status_code == 403
    assert phone.history() == []


def test_an_answered_call_is_connected_to_the_audio_stream(phone: Phone) -> None:
    ident = phone.dial()
    reply = phone.hook(f"/webhooks/twilio/voice/{ident}", {"AnsweredBy": "human"})
    assert reply.status_code == 200
    assert f'<Stream url="wss://voice.example.test/media/{ident}">' in reply.text
    assert phone.app.state.calls.live[ident].media_token in reply.text


def test_an_answering_machine_is_hung_up_on(phone: Phone) -> None:
    ident = phone.dial()
    reply = phone.hook(f"/webhooks/twilio/voice/{ident}", {"AnsweredBy": "machine_start"})
    assert "<Hangup" in reply.text and "<Stream" not in reply.text
    assert phone.history()[0]["outcome"] == "voicemail"
    assert phone.booking()["status"] == "no_answer"


@pytest.mark.parametrize("status", ["no-answer", "busy"])
def test_an_unanswered_call_is_tried_again(phone: Phone, status: str) -> None:
    ident = phone.dial()
    path = f"/webhooks/twilio/status/{ident}"
    assert phone.hook(path, {"CallStatus": status}).status_code == 204
    assert phone.history()[0]["outcome"] == "no_answer"
    assert phone.booking()["next_call_at_utc"]
    # Twilio may send the same news twice.
    assert phone.hook(path, {"CallStatus": status}).status_code == 204
    assert len(phone.history()) == 1


def _start(token: str) -> str:
    return json.dumps(
        {
            "event": "start",
            "start": {
                "streamSid": "MZ1",
                "callSid": "CA123",
                "customParameters": {"token": token},
            },
        }
    )


def test_the_audio_stream_needs_the_call_token_and_only_once(
    phone: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[tuple[str, str]] = []

    async def fake_run(websocket: Any, **kwargs: Any) -> None:
        ran.append((kwargs["stream_sid"], kwargs["call_sid"]))
        await websocket.close()

    monkeypatch.setattr(bot, "run_call", fake_run)
    ident = phone.dial()
    token = phone.app.state.calls.live[ident].media_token

    def connect(sent: str) -> None:
        with phone.client.websocket_connect(f"/media/{ident}") as socket:
            socket.send_text(json.dumps({"event": "connected"}))
            socket.send_text(_start(sent))
            socket.receive_text()

    for attempt in ("wrong", token, token):
        with pytest.raises(WebSocketDisconnect):
            connect(attempt)
    assert ran == [("MZ1", "CA123")]


class Mouth(FrameProcessor):
    """Stands in for text to speech: it only notes what it was asked to say."""

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            self.said.append(frame.text)
        await self.push_frame(frame, direction)


class Ears(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


def test_the_pipeline_greets_and_records_the_call_when_the_line_drops(
    phone: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    mouth = Mouth()
    monkeypatch.setattr(
        bot,
        "vendor_voice",
        lambda settings: bot.Voice(
            stt=Ears,
            tts=lambda language, speed: mouth,
            switch=lambda language, speed: None,
            serializer=lambda stream_sid, call_sid: TwilioFrameSerializer(
                stream_sid, params=TwilioFrameSerializer.InputParams(auto_hang_up=False)
            ),
        ),
    )
    ident = phone.dial()
    token = phone.app.state.calls.live[ident].media_token
    with phone.client.websocket_connect(f"/media/{ident}") as socket:
        socket.send_text(json.dumps({"event": "connected"}))
        socket.send_text(_start(token))
        for _ in range(100):
            if mouth.said:
                break
            time.sleep(0.05)
    for _ in range(100):
        if phone.history():
            break
        time.sleep(0.05)
    assert "Test Person" in mouth.said[0]
    assert phone.history()[0]["outcome"] == "failed"
    assert phone.app.state.calls.live == {}


async def test_a_turn_speaks_the_reply_and_says_when_the_call_is_over(phone: Phone) -> None:
    ident = phone.dial()
    center = phone.app.state.calls
    frames = await bot.reply_frames(center, ident, "stop calling me", lambda language: None)
    assert [type(f).__name__ for f in frames] == ["TTSSpeakFrame", "EndFrame"]
    assert phone.history()[0]["outcome"] == "opted_out"
    assert await bot.reply_frames(center, ident, "hello?", lambda language: None) == []


async def test_the_model_reads_an_unclear_answer_but_cannot_break_the_call() -> None:
    sent: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        content = json.dumps({"intent": "reschedule"})
        return httpx2.Response(200, json={"choices": [{"message": {"content": content}}]})

    assist = azure_assist(
        "https://res.openai.azure.com/",
        "small",
        "2024-10-21",
        "key",
        transport=httpx2.MockTransport(answer),
    )
    assert await assist("could we do it later in the week", "reminder") is Intent.RESCHEDULE
    assert str(sent[0].url) == (
        "https://res.openai.azure.com/openai/deployments/small/chat/completions"
        "?api-version=2024-10-21"
    )
    assert sent[0].headers["api-key"] == "key"

    broken = azure_assist(
        "https://res.openai.azure.com",
        "small",
        "2024-10-21",
        "key",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(500)),
    )
    assert await broken("anything", "reminder") is Intent.UNCLEAR


async def test_the_real_speech_services_accept_our_settings() -> None:
    """Builds them without connecting, to catch a setting the libraries do not know."""
    voice = bot.vendor_voice(load_settings(**VOICE))
    assert voice.stt()
    assert voice.tts("hi-IN", 1.1)
    assert voice.switch("en-IN", 1.0)
    assert voice.serializer("MZ1", "CA123")
