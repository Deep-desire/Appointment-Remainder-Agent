"""Plivo calls, incoming and outgoing, with stand-ins. No telephone rings."""

import json
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from plivo.utils.signature_v3 import construct_post_url, get_signature_v3
from starlette.websockets import WebSocketDisconnect

from app.agent import bot
from app.core.config import ConfigError, load_settings
from app.main import create_app
from app.telephony.plivo import PlivoTelephony
from tests.integration.test_api import Api
from tests.integration.test_voice import NOW, PUBLIC

TOKEN = "p" * 32
CUSTOMER = "+919876543210"
OWNER = "+919000000077"
BUSINESS = "+918000000000"
PLIVO: dict[str, Any] = {
    "app_env": "dev",
    "mock_mode": True,
    "voice": "real",
    "public_base_url": PUBLIC,
    "allowed_test_numbers": f"{CUSTOMER},{OWNER}",
    "phone_provider": "plivo",
    "plivo_auth_id": "MA" + "0" * 18,
    "plivo_auth_token": TOKEN,
    "plivo_phone_number": BUSINESS,
    "owner_phone_number": OWNER,
    "inbound_sector": "dental",
    "deepgram_api_key": "deepgram-key",
}


class FakeCalls:
    def __init__(self) -> None:
        self.made: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.cancelled: list[str] = []

    def create(self, **kwargs: Any) -> Any:
        self.made.append(kwargs)
        return SimpleNamespace(request_uuid="req-1")

    def delete(self, uuid: str) -> None:
        self.deleted.append(uuid)

    def cancel(self, uuid: str) -> None:
        self.cancelled.append(uuid)


class Phone:
    def __init__(self, **settings: Any) -> None:
        self.app = create_app(load_settings(**{**PLIVO, **settings}))
        self.plivo = FakeCalls()
        center = self.app.state.calls
        center.telephony = PlivoTelephony(SimpleNamespace(calls=self.plivo), BUSINESS, PUBLIC)
        center._clock = lambda: NOW
        self.client = TestClient(self.app, base_url="http://localhost:8000")
        self.api = Api(self.client)

    def book(self, **changes: Any) -> Any:
        return self.api.book(start="2027-01-05T14:00", **changes).json()

    def hook(self, path: str, form: dict[str, str], signature: str | None = None) -> Any:
        nonce = "12345"
        signed = construct_post_url(PUBLIC + path, dict(form)).decode()
        signature = signature or get_signature_v3(TOKEN.encode(), signed, nonce.encode()).decode()
        headers = {"X-Plivo-Signature-V3": signature, "X-Plivo-Signature-V3-Nonce": nonce}
        return self.client.post(path, data=form, headers=headers)

    def ring(self, caller: str = "919876543210", **form: str) -> Any:
        return self.hook(
            "/webhooks/plivo/inbound",
            {"CallUUID": "in-1", "From": caller, "To": "918000000000", **form},
        )

    def nobody_answers(self, caller: str = "919876543210", status: str = "no-answer") -> Any:
        return self.hook(
            "/webhooks/plivo/inbound/after",
            {"CallUUID": "in-1", "From": caller, "To": "918000000000", "DialStatus": status},
        )

    def live(self) -> Any:
        (call,) = self.app.state.calls.live.values()
        return call

    def say(self, *lines: str) -> str:
        center = self.app.state.calls
        call = self.live()
        said: list[str] = []
        for line in lines:
            assert self.client.portal
            _, said = self.client.portal.call(center.say, call.id, line)
        return " ".join(said)

    def history(self) -> Any:
        return self.api.get("/calls").json()

    def booking(self) -> Any:
        return self.api.get("/appointments?sector=dental").json()[0]


@pytest.fixture
def phone() -> Any:
    value = Phone()
    with value.client:
        yield value


def stream_url(xml: str) -> str:
    return xml.split("<Stream", 1)[1].split(">", 1)[1].split("</Stream>")[0]


def test_plivo_with_deepgram_voices_needs_no_twilio_or_cartesia_keys() -> None:
    with pytest.raises(ConfigError) as caught:
        load_settings(
            app_env="dev",
            mock_mode=True,
            voice="real",
            phone_provider="plivo",
        )
    message = str(caught.value)
    assert "PLIVO_AUTH_TOKEN" in message and "DEEPGRAM_API_KEY" in message
    assert "TWILIO" not in message and "CARTESIA" not in message


def test_the_owners_mobile_must_be_a_test_number_outside_production() -> None:
    with pytest.raises(ConfigError, match="OWNER_PHONE_NUMBER"):
        load_settings(**{**PLIVO, "allowed_test_numbers": CUSTOMER})


def test_a_reminder_is_placed_through_plivo(phone: Phone) -> None:
    ident = phone.api.send("POST", "/calls", {"appointment_id": phone.book()["id"]}).json()["id"]
    (made,) = phone.plivo.made
    assert (made["from_"], made["to_"]) == (BUSINESS, CUSTOMER)
    assert made["answer_url"] == f"{PUBLIC}/webhooks/plivo/answer/{ident}"
    assert made["hangup_url"] == f"{PUBLIC}/webhooks/plivo/hangup/{ident}"
    assert made["machine_detection"] == "true"

    reply = phone.hook(f"/webhooks/plivo/answer/{ident}", {"CallUUID": "out-1"})
    assert 'bidirectional="true"' in reply.text and 'keepCallAlive="true"' in reply.text
    token = phone.app.state.calls.live[ident].media_token
    assert stream_url(reply.text) == f"wss://voice.example.test/media/plivo/{ident}/{token}"


def test_a_reminder_nobody_answers_is_tried_again(phone: Phone) -> None:
    ident = phone.api.send("POST", "/calls", {"appointment_id": phone.book()["id"]}).json()["id"]
    phone.hook(f"/webhooks/plivo/hangup/{ident}", {"CallStatus": "completed"})
    assert phone.history()[0]["outcome"] == "no_answer"
    assert phone.booking()["next_call_at_utc"]


def test_a_reminder_to_an_answering_machine_is_ended(phone: Phone) -> None:
    ident = phone.api.send("POST", "/calls", {"appointment_id": phone.book()["id"]}).json()["id"]
    phone.hook(f"/webhooks/plivo/answer/{ident}", {"CallUUID": "out-1"})
    phone.hook(f"/webhooks/plivo/machine/{ident}", {"Machine": "true", "CallUUID": "out-1"})
    assert phone.history()[0]["outcome"] == "voicemail"
    assert phone.plivo.deleted == ["out-1"]


def test_an_incoming_call_rings_the_owner_for_ten_seconds(phone: Phone) -> None:
    xml = phone.ring().text
    assert 'timeout="10"' in xml and f"<Number>{OWNER}</Number>" in xml
    assert 'confirmKey="1"' in xml and f'action="{PUBLIC}/webhooks/plivo/inbound/after"' in xml
    assert phone.app.state.calls.live == {}


def test_an_unsigned_incoming_call_is_refused(phone: Phone) -> None:
    for path in ("/webhooks/plivo/inbound", "/webhooks/plivo/inbound/after"):
        assert phone.hook(path, {"From": "919876543210"}, signature="x").status_code == 403


def test_when_the_owner_answers_the_agent_stays_out(phone: Phone) -> None:
    reply = phone.nobody_answers(status="completed")
    assert "<Hangup" in reply.text and "<Stream" not in reply.text
    assert phone.app.state.calls.live == {} and phone.history() == []


def test_a_known_caller_can_confirm_their_booking(phone: Phone) -> None:
    phone.book()
    assert "<Stream" in phone.nobody_answers().text
    opening = phone.live().conversation.transcript[0][1]
    assert "धन्यवाद" in opening and "Test Person" in opening
    assert "Teeth cleaning" not in opening
    assert "Teeth cleaning" in phone.say("yes speaking")
    phone.say("yes I am coming", "no thank you")
    assert phone.booking()["status"] == "confirmed"
    (record,) = phone.history()
    assert (record["direction"], record["outcome"]) == ("incoming", "confirmed")


def test_a_known_caller_who_hangs_up_changes_nothing(phone: Phone) -> None:
    phone.book()
    phone.nobody_answers()
    phone.hook("/webhooks/plivo/inbound/hangup", {"CallUUID": "in-1"})
    assert phone.booking()["status"] == "pending" and phone.booking()["team_reason"] is None
    assert phone.history()[0]["direction"] == "incoming"


def test_someone_else_on_a_known_number_hears_no_details(phone: Phone) -> None:
    phone.book()
    phone.nobody_answers()
    heard = phone.say("no", "what are your timings")
    assert "Teeth cleaning" not in " ".join(t for _, t in phone.live().conversation.transcript)
    assert heard and not phone.live().conversation.ended
    phone.say("bye")
    # Their reminder calls must carry on: the booking is left as it was.
    assert phone.booking()["status"] == "pending" and phone.booking()["team_reason"] is None
    assert "from someone else" in phone.history()[0]["summary"]


@pytest.mark.parametrize("caller", ["919000000055", "anonymous"])
def test_an_unknown_caller_gets_answers_and_a_call_back(phone: Phone, caller: str) -> None:
    assert "<Stream" in phone.nobody_answers(caller).text
    assert "धन्यवाद" in phone.live().conversation.transcript[0][1]
    assert "parking" in phone.say("is parking available").lower()
    phone.say("I want to book an appointment", "bye")
    (record,) = phone.history()
    assert (record["outcome"], record["direction"]) == ("callback_needed", "incoming")
    assert "book an appointment" in record["summary"]
    assert phone.api.get("/appointments?sector=dental").json() == []


def test_a_caller_who_says_stop_is_not_called_again(phone: Phone) -> None:
    phone.nobody_answers("919876543210")
    phone.say("please stop calling me")
    booked = phone.book()
    reply = phone.api.send("POST", "/calls", {"appointment_id": booked["id"]})
    assert reply.status_code == 409


def test_without_an_owner_number_the_agent_answers_at_once() -> None:
    phone = Phone(owner_phone_number=None)
    with phone.client:
        assert "<Stream" in phone.ring().text


def test_the_plivo_audio_stream_opens_once_with_its_token(
    phone: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[tuple[str, str]] = []

    async def fake_run(websocket: Any, **kwargs: Any) -> None:
        ran.append((kwargs["stream_sid"], kwargs["call_sid"]))
        await websocket.close()

    monkeypatch.setattr(bot, "run_call", fake_run)
    path = urlsplit(stream_url(phone.nobody_answers().text)).path
    start = json.dumps({"event": "start", "start": {"streamId": "S1", "callId": "in-1"}})
    for target in (path.rsplit("/", 1)[0] + "/wrong", path, path):
        with pytest.raises(WebSocketDisconnect), phone.client.websocket_connect(target) as socket:
            socket.send_text(start)
            socket.receive_text()
    assert ran == [("S1", "in-1")]


async def test_deepgram_speaks_both_languages_and_plivo_audio_accepts_our_settings() -> None:
    voice = bot.vendor_voice(load_settings(**PLIVO))
    assert voice.stt()
    assert voice.tts("hi-IN", 1.1)
    assert voice.serializer("S1", "in-1")
    for language, suffix in (("hi-IN", "-hi"), ("en-IN", "-en")):
        change = voice.switch(language, 1.0)
        assert change and change.delta.voice.endswith(suffix)  # type: ignore[attr-defined]
