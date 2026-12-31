from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from azure.core.exceptions import ServiceRequestError
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app
from app.repositories.cosmos import CosmosStore
from tests.fake_cosmos import FakeContainer

IST = ZoneInfo("Asia/Kolkata")


def at(days: int, hour: int = 11) -> str:
    """A local wall-clock time `days` working days ahead. Sundays do not count, so that
    different numbers are always different dates."""
    day = datetime.now(IST).date()
    while days:
        day += timedelta(days=1)
        days -= day.weekday() != 6
    return f"{day.isoformat()}T{hour:02d}:00"


class Api:
    def __init__(self, client: TestClient, role: str = "admin") -> None:
        self.client = client
        login = client.post("/auth/dev-login", json={"email": "a@example.com", "role": role})
        self.auth = {"Authorization": f"Bearer {login.json()['token']}"}

    def get(self, path: str) -> Any:
        return self.client.get(path, headers=self.auth)

    def send(self, method: str, path: str, body: Any = None, key: str | None = None) -> Any:
        headers = {**self.auth, "Idempotency-Key": key or uuid4().hex}
        return self.client.request(method, path, json=body, headers=headers)

    def book(self, key: str | None = None, **changes: Any) -> Any:
        body = {
            "sector": "dental",
            "name": "Test Person",
            "phone": "98765 43210",
            "service": "Teeth cleaning",
            "staff": "Dr. A",
            "start": at(3),
            "minutes": 30,
        }
        return self.send("POST", "/appointments", {**body, **changes}, key)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(load_settings(app_env="dev", mock_mode=True)))


@pytest.fixture
def api(client: TestClient) -> Api:
    return Api(client)


@pytest.mark.parametrize(
    "path", ["/me", "/sectors", "/appointments?sector=dental", "/dashboard?sector=dental"]
)
def test_data_needs_a_login(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer forged.token"}).status_code == 401


def test_the_token_names_the_user(api: Api) -> None:
    assert api.get("/me").json() == {"email": "a@example.com", "role": "admin"}


def test_a_viewer_cannot_change_anything(client: TestClient) -> None:
    viewer = Api(client, "viewer")
    assert viewer.book().status_code == 403
    assert viewer.get("/appointments?sector=dental").status_code == 200


def test_there_is_no_development_login_with_real_services(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CosmosStore(FakeContainer(), FakeContainer(), "client1", config=FakeContainer())
    monkeypatch.setattr("app.api.deps.open_cosmos", lambda settings: store)
    settings = load_settings(app_env="dev", mock_mode=True).model_copy(update={"mock_mode": False})
    real = TestClient(create_app(settings))
    body = {"email": "a@example.com", "role": "admin"}
    assert real.post("/auth/dev-login", json=body).status_code == 404
    assert real.post("/sample-data").status_code == 401


def test_the_six_sectors_are_served(api: Api) -> None:
    sectors = api.get("/sectors").json()
    assert len(sectors) == 6
    assert {"sector", "label", "scripts", "faqs", "services"} <= set(sectors[0])


def test_booking_appears_in_the_list(api: Api) -> None:
    created = api.book()
    assert created.status_code == 201, created.text
    item = created.json()
    assert (item["phone"], item["status"], item["staff"]) == ("+919876543210", "pending", "Dr. A")
    assert item["start_utc"].endswith("Z") and item["next_call_at_utc"]
    listed = api.get("/appointments?sector=dental").json()
    assert [a["id"] for a in listed] == [item["id"]]
    assert api.get("/appointments?sector=salon").json() == []


def test_a_retried_create_books_once(api: Api) -> None:
    assert api.book("same").json()["id"] == api.book("same").json()["id"]
    assert len(api.get("/appointments?sector=dental").json()) == 1


def test_writes_need_an_idempotency_key(api: Api) -> None:
    response = api.client.post("/appointments", json={}, headers=api.auth)
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("changes", "status", "message"),
    [
        ({"phone": "123"}, 422, "phone number"),
        ({"start": "2020-01-01T10:00"}, 422, "future"),
        ({"sector": "nope"}, 404, "sector"),
    ],
)
def test_bad_bookings_are_explained(
    api: Api, changes: dict[str, str], status: int, message: str
) -> None:
    response = api.book(**changes)
    assert response.status_code == status
    assert message in response.json()["detail"]


def test_a_taken_slot_is_refused(api: Api) -> None:
    api.book()
    clash = api.book(staff="dr. a ")
    assert clash.status_code == 409
    assert "already booked" in clash.json()["detail"]


def test_edit_moves_the_booking_and_frees_the_old_time(api: Api) -> None:
    item = api.book().json()
    edited = api.send("PATCH", f"/appointments/{item['id']}", {"start": at(4), "name": "New Name"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["name"] == "New Name"
    assert edited.json()["start_utc"] != item["start_utc"]
    assert api.book().status_code == 201


def test_confirm_then_cancel(api: Api) -> None:
    ident = api.book().json()["id"]
    assert api.send("POST", f"/appointments/{ident}/confirm").json()["status"] == "confirmed"
    cancelled = api.send("POST", f"/appointments/{ident}/cancel", {"reason": "Travelling"})
    assert cancelled.json()["status"] == "cancelled"
    assert api.send("POST", f"/appointments/{ident}/confirm").status_code == 422


def test_unknown_booking(api: Api) -> None:
    assert api.send("POST", "/appointments/nope/confirm").status_code == 404


def test_sample_data_fills_the_dashboard_once(api: Api) -> None:
    assert api.send("POST", "/sample-data").status_code == 204
    first = api.get("/dashboard?sector=dental").json()
    assert api.send("POST", "/sample-data").status_code == 204
    assert api.get("/dashboard?sector=dental").json()["counts"] == first["counts"]
    assert first["counts"]["upcoming"] == 5
    assert first["needs_team"] and first["next_calls"] and first["staff_load"]


def test_staff_close_a_follow_up_with_their_own_choice(api: Api) -> None:
    api.send("POST", "/sample-data")
    item = api.get("/dashboard?sector=dental").json()["needs_team"]
    flagged = next(a for a in item if a["status"] == "needs_team")
    path = f"/appointments/{flagged['id']}/follow-up"
    assert api.send("POST", path, {}).status_code == 422
    done = api.send("POST", path, {"resolution": "call_again"})
    assert done.json()["status"] == "pending", done.text


def test_bookings_in_cosmos_survive_a_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    bookings, people = FakeContainer(), FakeContainer()
    monkeypatch.setattr(
        "app.api.deps.open_cosmos",
        lambda settings: CosmosStore(bookings, people, settings.tenant_id, config=FakeContainer()),
    )
    settings = load_settings(
        app_env="dev",
        mock_mode=True,
        storage="cosmos",
        cosmos_endpoint="https://example.invalid",
        cosmos_key="k",
        cosmos_database="d",
    )
    assert Api(TestClient(create_app(settings))).book().status_code == 201
    restarted = Api(TestClient(create_app(settings)))
    assert [a["name"] for a in restarted.get("/appointments?sector=dental").json()] == [
        "Test Person"
    ]


def test_startup_stops_with_a_clear_message_when_cosmos_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Unreachable(CosmosStore):
        async def check(self) -> None:
            raise ServiceRequestError("secret-detail")

    monkeypatch.setattr(
        "app.api.deps.open_cosmos",
        lambda settings: Unreachable(
            FakeContainer(), FakeContainer(), "client1", config=FakeContainer()
        ),
    )
    settings = load_settings(
        app_env="dev",
        mock_mode=True,
        storage="cosmos",
        cosmos_endpoint="https://example.invalid",
        cosmos_key="k",
        cosmos_database="d",
    )
    with (
        pytest.raises(RuntimeError, match="Cannot reach Cosmos DB") as error,
        TestClient(create_app(settings)),
    ):
        pass
    assert "secret-detail" not in str(error.value)
