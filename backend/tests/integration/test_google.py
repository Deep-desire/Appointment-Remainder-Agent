"""Connecting and syncing Google Calendar, against a stand-in for Google's API."""

import json
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, load_settings
from app.integrations import google_calendar
from app.main import create_app
from tests.integration.test_api import Api

IST = ZoneInfo("Asia/Kolkata")
SECRET = "s" * 40


def timed(days: int, hour: int = 11) -> dict[str, str]:
    day = datetime.now(IST).date() + timedelta(days=days)
    return {"dateTime": f"{day.isoformat()}T{hour:02d}:00:00+05:30"}


def item(ident: str, days: int = 2, **changes: Any) -> dict[str, Any]:
    return {
        "id": ident,
        "status": "confirmed",
        "updated": "2027-01-01T00:00:00Z",
        "summary": ident,
        "start": timed(days),
        "end": timed(days, 12),
        **changes,
    }


class FakeGoogle:
    def __init__(self) -> None:
        self.pages: list[list[dict[str, Any]]] = [[item("test 1"), item("test 2", 3)]]
        self.requests: list[httpx2.Request] = []
        self.token_error = ""
        self.expire_sync_token = False
        self.calendar: dict[str, dict[str, Any]] = {}  # events written by the app

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path == "/token":
            form = parse_qs(request.content.decode())
            if self.token_error:
                return httpx2.Response(400, json={"error": self.token_error})
            extra = (
                {"refresh_token": "refresh-secret"}
                if form["grant_type"] == ["authorization_code"]
                else {}
            )
            return httpx2.Response(200, json={"access_token": "access-secret", **extra})
        if request.url.path == "/revoke":
            return httpx2.Response(200)
        if request.method != "GET":
            return self.write(request)
        query = dict(request.url.params)
        if self.expire_sync_token and "syncToken" in query:
            return httpx2.Response(410, json={"error": {"message": "Gone"}})
        number = int(query.get("pageToken", "0"))
        body: dict[str, Any] = {"items": self.pages[number]}
        if number + 1 < len(self.pages):
            body["nextPageToken"] = str(number + 1)
        else:
            body["nextSyncToken"] = "sync-1"
        return httpx2.Response(200, json=body)

    def write(self, request: httpx2.Request) -> httpx2.Response:
        ident = request.url.path.rsplit("/", 1)[1]
        body = json.loads(request.content) if request.content else {}
        if request.method == "POST":
            if body["id"] in self.calendar:
                return httpx2.Response(409, json={"error": {"message": "duplicate"}})
            self.calendar[body["id"]] = body
        elif ident not in self.calendar:
            return httpx2.Response(404 if request.method == "PATCH" else 410)
        elif request.method == "PATCH":
            self.calendar[ident].update(body)
        else:
            del self.calendar[ident]
        return httpx2.Response(200, json=body)

    def listings(self) -> list[dict[str, str]]:
        return [dict(r.url.params) for r in self.requests if r.url.path.endswith("/events")]


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    monkeypatch.setattr(google_calendar, "TRANSPORT", httpx2.MockTransport(fake))
    return fake


def settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "dev",
        "mock_mode": True,
        "app_secret": SECRET,
        "google_client_id": "client-id",
        "google_client_secret": "client-secret",
        "google_redirect_uri": "http://localhost:8000/auth/google/callback",
    }
    return load_settings(**{**values, **changes})


@pytest.fixture
def client(google: FakeGoogle) -> TestClient:
    return TestClient(create_app(settings()))


def connect(client: TestClient, sector: str = "dental") -> Any:
    api = Api(client)
    url = api.send("POST", "/calendar/google/connect", {"sector": sector}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    return client.get(
        "/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False
    )


def names(client: TestClient) -> list[str]:
    return [a["name"] for a in Api(client).get("/appointments?sector=dental").json()]


def test_the_sign_in_link_asks_for_events_of_own_calendars_only(client: TestClient) -> None:
    reply = Api(client).send("POST", "/calendar/google/connect", {"sector": "dental"})
    url = urlsplit(reply.json()["url"])
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert query["scope"] == ["https://www.googleapis.com/auth/calendar.events.owned"]
    assert (query["access_type"], query["prompt"]) == (["offline"], ["consent"])


def test_connecting_imports_the_events(client: TestClient, google: FakeGoogle) -> None:
    done = connect(client)
    assert done.status_code == 303
    assert done.headers["location"] == "http://localhost:5173/#import?google=connected"
    assert names(client) == ["test 1", "test 2"]
    status = Api(client).get("/calendar/google").json()
    assert (status["connected"], status["sector"], status["added"]) == (True, "dental", 2)
    first = google.listings()[0]
    assert first["singleEvents"] == "true" and "timeMin" in first and "syncToken" not in first


def test_the_first_read_goes_back_a_week(client: TestClient, google: FakeGoogle) -> None:
    connect(client)
    since = datetime.fromisoformat(google.listings()[0]["timeMin"])
    assert timedelta(days=6) < datetime.now(IST) - since < timedelta(days=8)


def test_later_checks_use_the_sync_token(client: TestClient, google: FakeGoogle) -> None:
    connect(client)
    google.pages = [[item("test 3", 4)], [{"id": "test 1", "status": "cancelled"}]]
    reply = Api(client).send("POST", "/calendar/google/sync")
    assert (reply.json()["added"], reply.json()["cancelled"]) == (1, 1)
    later = google.listings()[1]
    assert later["syncToken"] == "sync-1" and "timeMin" not in later
    assert names(client) == ["test 1", "test 2", "test 3"]


def test_an_expired_sync_token_means_a_full_read(client: TestClient, google: FakeGoogle) -> None:
    connect(client)
    google.expire_sync_token = True
    assert Api(client).send("POST", "/calendar/google/sync").status_code == 200
    assert "timeMin" in google.listings()[-1]


def test_an_expired_google_sign_in_asks_to_connect_again(
    client: TestClient, google: FakeGoogle
) -> None:
    connect(client)
    google.token_error = "invalid_grant"
    reply = Api(client).send("POST", "/calendar/google/sync")
    assert reply.status_code == 502 and "Connect again" in reply.json()["detail"]
    assert "Connect again" in Api(client).get("/calendar/google").json()["error"]


def test_refuses_a_forged_sign_in_answer(client: TestClient, google: FakeGoogle) -> None:
    reply = client.get(
        "/auth/google/callback", params={"code": "c", "state": "forged.x"}, follow_redirects=False
    )
    assert "google=failed" in reply.headers["location"]
    assert google.requests == []


def test_saying_no_at_google_returns_to_the_app(client: TestClient) -> None:
    reply = client.get(
        "/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False
    )
    assert "google=failed" in reply.headers["location"]


def test_disconnecting_forgets_the_token(client: TestClient, google: FakeGoogle) -> None:
    connect(client)
    assert Api(client).send("DELETE", "/calendar/google").status_code == 204
    assert Api(client).get("/calendar/google").json()["connected"] is False
    assert google.requests[-1].url.path == "/revoke"
    assert names(client) == ["test 1", "test 2"]


def test_only_an_admin_can_connect(client: TestClient) -> None:
    staff = Api(client, "staff")
    assert staff.send("POST", "/calendar/google/connect", {"sector": "dental"}).status_code == 403


def test_says_which_settings_are_missing(google: FakeGoogle) -> None:
    client = TestClient(create_app(settings(app_secret=None, google_client_id=None)))
    status = Api(client).get("/calendar/google").json()
    assert status["missing"] == ["GOOGLE_CLIENT_ID", "APP_SECRET"]
    reply = Api(client).send("POST", "/calendar/google/connect", {"sector": "dental"})
    assert reply.status_code == 409


def write_back(client: TestClient, on: bool = True) -> Any:
    return Api(client).send("PUT", "/calendar/google", {"write_back": on})


def when(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_nothing_is_written_to_google_until_switched_on(
    client: TestClient, google: FakeGoogle
) -> None:
    connect(client)
    Api(client).book()
    assert google.calendar == {}


def test_bookings_made_in_the_app_reach_google(client: TestClient, google: FakeGoogle) -> None:
    connect(client)
    Api(client).book(name="Before")  # made before the switch: sent when it is switched on
    assert write_back(client).json()["write_back"] is True
    Api(client).book(name="After", start=timed(4)["dateTime"][:16])
    assert sorted(e["summary"] for e in google.calendar.values()) == [
        "Teeth cleaning - After",
        "Teeth cleaning - Before",
    ]
    assert Api(client).send("POST", "/calendar/google/sync").status_code == 200
    assert len(google.calendar) == 2


def test_moving_and_cancelling_in_the_app_changes_the_event(
    client: TestClient, google: FakeGoogle
) -> None:
    connect(client)
    write_back(client)
    api = Api(client)
    booked = api.book().json()
    moved = timed(5, 15)["dateTime"]
    api.send("PATCH", f"/appointments/{booked['id']}", {"start": moved[:16]})
    (sent,) = google.calendar.values()
    assert when(sent["start"]["dateTime"]) == when(moved)
    api.send("POST", f"/appointments/{booked['id']}/cancel", {"reason": ""})
    assert google.calendar == {}


def test_moving_an_imported_booking_in_the_app_moves_the_google_event(
    client: TestClient, google: FakeGoogle
) -> None:
    google.calendar["test 1"] = {"id": "test 1"}
    google.pages = [[item("test 1")]]
    connect(client)
    write_back(client)
    api = Api(client)
    (booked,) = api.get("/appointments?sector=dental").json()
    api.send("PATCH", f"/appointments/{booked['id']}", {"start": timed(6, 16)["dateTime"][:16]})
    assert list(google.calendar) == ["test 1"]
    assert when(google.calendar["test 1"]["start"]["dateTime"]) == when(timed(6, 16)["dateTime"])


def test_a_refused_write_is_shown_and_the_booking_is_kept(
    client: TestClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect(client)
    write_back(client)
    monkeypatch.setattr(
        google, "write", lambda _: httpx2.Response(403, json={"error": {"message": "no access"}})
    )
    assert Api(client).book().status_code == 201
    assert "no access" in Api(client).get("/calendar/google").json()["error"]
