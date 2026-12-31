"""Call desk, automatic calling and call history, with simulated telephony."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app
from tests.integration.test_api import Api, at


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(load_settings(app_env="dev", mock_mode=True)))


@pytest.fixture
def api(client: TestClient) -> Api:
    return Api(client)


def start(api: Api, **booking: Any) -> Any:
    booked = api.book(**booking).json()
    return api.send("POST", "/calls", {"appointment_id": booked["id"]})


def say(api: Api, call_id: str, *lines: str) -> Any:
    for line in lines:
        reply = api.send("POST", f"/calls/{call_id}/say", {"text": line})
    return reply.json()


def test_a_simulated_call_confirms_and_is_kept_in_history(api: Api) -> None:
    call = start(api)
    assert call.status_code == 201, call.text
    ident = call.json()["id"]
    assert "Test Person" in call.json()["transcript"][0][1]
    assert api.get("/calls/desk").json()["live"][0]["id"] == ident
    done = say(api, ident, "yes", "yes I am coming", "no thank you")
    assert done["ended"] is True
    assert api.get("/appointments?sector=dental").json()[0]["status"] == "confirmed"
    (record,) = api.get("/calls?sector=dental").json()
    assert (record["outcome"], record["name"]) == ("confirmed", "Test Person")
    assert len(record["transcript"]) > 5
    assert api.get("/calls/desk").json()["live"] == []


def test_no_answer_is_recorded_and_tried_again(api: Api) -> None:
    ident = start(api).json()["id"]
    assert api.send("POST", f"/calls/{ident}/end?outcome=no_answer").status_code == 204
    (booking,) = api.get("/appointments?sector=dental").json()
    assert booking["status"] == "no_answer" and booking["next_call_at_utc"]


def test_an_opted_out_number_is_never_called_again(api: Api) -> None:
    ident = start(api).json()["id"]
    say(api, ident, "stop calling me")
    again = start(api, start=at(5), staff="Dr. B")
    assert again.status_code == 409 and "no calls" in again.json()["detail"]


@pytest.mark.parametrize(
    ("booking", "reason"), [({"phone": ""}, "phone number"), ({}, "already in progress")]
)
def test_refuses_calls_that_must_not_be_made(
    api: Api, booking: dict[str, Any], reason: str
) -> None:
    first = start(api, **booking)
    if reason == "already in progress":
        first = api.send("POST", "/calls", {"appointment_id": first.json()["appointment_id"]})
    assert first.status_code == 409 and reason in first.json()["detail"]


def test_calls_at_once_are_limited(api: Api) -> None:
    api.send("PUT", "/business", {"max_concurrent_calls": 1})
    assert start(api).status_code == 201
    assert start(api, start=at(4), staff="Dr. B", phone="9000000002").status_code == 409


async def test_automatic_calling_dials_what_is_due(client: TestClient, api: Api) -> None:
    api.send("PUT", "/sectors/dental", {"lead_hours": 168})  # so that it is due now
    api.book()
    center = client.app.state.calls  # type: ignore[attr-defined]
    now = center._clock()
    center._clock = lambda: now + timedelta(days=1)
    await center.tick()
    assert api.get("/calls/desk").json()["live"] == []  # switched off
    api.send("PUT", "/business", {"auto_calling": True})
    await center.tick()
    assert len(api.get("/calls/desk").json()["live"]) == 1
    await center.tick()
    assert len(api.get("/calls/desk").json()["live"]) == 1  # not dialled twice
    assert api.send("POST", "/calls/queue/stop").json()["auto_calling"] is False


def test_a_viewer_cannot_start_a_call(client: TestClient, api: Api) -> None:
    booked = api.book().json()
    viewer = Api(client, "viewer")
    reply = viewer.send("POST", "/calls", {"appointment_id": booked["id"]})
    assert reply.status_code == 403
