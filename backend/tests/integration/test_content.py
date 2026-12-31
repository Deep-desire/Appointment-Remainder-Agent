"""Editing sector settings and knowledge, the audit log, customers, slots and export."""

from io import BytesIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.core.config import load_settings
from app.main import create_app
from tests.integration.test_api import Api, at


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(load_settings(app_env="dev", mock_mode=True)))


@pytest.fixture
def api(client: TestClient) -> Api:
    return Api(client)


def sector(api: Api, name: str = "dental") -> Any:
    return next(s for s in api.get("/sectors").json() if s["sector"] == name)


def test_an_admin_changes_the_call_rules(api: Api) -> None:
    changes = {"lead_hours": 4, "calling_hours": [9, 18], "retries": {"max": 2, "wait_minutes": 30}}
    reply = api.send("PUT", "/sectors/dental", changes)
    assert reply.status_code == 200, reply.text
    assert (sector(api)["lead_hours"], sector(api)["calling_hours"]) == (4, [9, 18])
    assert sector(api, "lab")["lead_hours"] == 24


@pytest.mark.parametrize(
    "changes",
    [
        {"calling_hours": [19, 9]},
        {"identity_check": False},  # a health sector
        {"sector": "lab"},
        {"scripts": {"greeting": {"en": "Hi {nobody}", "hi": "x"}}},
    ],
)
def test_refuses_settings_that_break_the_rules(api: Api, changes: dict[str, Any]) -> None:
    assert api.send("PUT", "/sectors/dental", changes).status_code == 422
    assert sector(api)["lead_hours"] == 24 and sector(api)["identity_check"] is True


def test_only_an_admin_changes_settings(client: TestClient) -> None:
    staff = Api(client, "staff")
    assert staff.send("PUT", "/sectors/dental", {"lead_hours": 4}).status_code == 403


def test_one_script_is_changed_and_the_defaults_come_back(api: Api) -> None:
    before = sector(api)["scripts"]
    new = {"en": "Bye {name}.", "hi": "नमस्ते {name}।"}
    api.send("PUT", "/sectors/dental", {"scripts": {"closing": new}})
    assert sector(api)["scripts"]["closing"] == new
    assert sector(api)["scripts"]["greeting"] == before["greeting"]
    assert api.send("DELETE", "/sectors/dental/scripts").status_code == 200
    assert sector(api)["scripts"] == before


def ask(api: Api, question: str) -> Any:
    body = {"sector": "dental", "question": question}
    return api.send("POST", "/knowledge/test", body).json()


def test_answers_only_from_approved_knowledge(api: Api) -> None:
    assert "parking" in ask(api, "Is there parking?")["answer"].lower()
    assert ask(api, "Do you sell bicycles?")["answer"] is None


def test_an_uploaded_document_answers_until_switched_off(api: Api) -> None:
    text = b"Wheelchair access\n\nA wheelchair ramp is at the rear entrance of the clinic."
    reply = api.client.post(
        "/knowledge/documents",
        headers=api.auth,
        data={"sector": "dental"},
        files={"file": ("access.txt", text, "text/plain")},
    )
    assert reply.status_code == 201, reply.text
    document = reply.json()
    assert "ramp" in ask(api, "Is there a wheelchair ramp?")["answer"]
    api.send("PATCH", f"/knowledge/documents/{document['id']}", {"enabled": False})
    assert ask(api, "Is there a wheelchair ramp?")["answer"] is None
    assert api.send("DELETE", f"/knowledge/documents/{document['id']}").status_code == 204
    assert api.get("/knowledge/documents?sector=dental").json() == []


def test_refuses_a_file_it_cannot_read(api: Api) -> None:
    reply = api.client.post(
        "/knowledge/documents",
        headers=api.auth,
        data={"sector": "dental"},
        files={"file": ("x.exe", b"MZ", "application/octet-stream")},
    )
    assert reply.status_code == 422


def test_changes_are_recorded(api: Api) -> None:
    booked = api.book().json()
    api.send("POST", f"/appointments/{booked['id']}/confirm")
    entries = api.get("/audit").json()
    assert [e["action"] for e in entries] == ["Booking confirmed", "Booking added"]
    assert entries[0]["actor"] == "a@example.com" and entries[0]["target"] == booked["id"]


def test_a_refused_booking_leaves_no_customer(api: Api) -> None:
    api.book(name="First")
    assert api.book(name="Second", phone="9000000002").status_code == 409
    assert [c["name"] for c in api.get("/customers").json()] == ["First"]


def test_a_customer_record_can_be_corrected(api: Api) -> None:
    api.book()
    (person,) = api.get("/customers").json()
    body = {"name": "New Name", "phone": "90000 00009", "email": "N@Example.com", "language": None}
    assert api.send("PUT", f"/customers/{person['id']}", body).json()["phone"] == "+919000000009"
    assert api.get("/appointments?sector=dental").json()[0]["name"] == "New Name"


def test_free_times_and_moving_to_one(api: Api) -> None:
    booked = api.book().json()
    slots = api.get(f"/slots?appointment_id={booked['id']}").json()
    assert len(slots) > 5
    moved = api.send("POST", f"/appointments/{booked['id']}/reschedule", {"start": at(4, 12)})
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "pending"  # chosen by staff, so still to be told


def test_exports_the_bookings_to_excel(api: Api) -> None:
    api.book(name="=HYPERLINK(1)")
    reply = api.get("/appointments/export?sector=dental")
    assert reply.status_code == 200
    sheet = load_workbook(BytesIO(reply.content)).active
    assert sheet is not None
    rows = list(sheet.values)
    assert rows[0][:3] == ("Name", "Phone", "Email")
    assert rows[1][0] == "'=HYPERLINK(1)"  # never run as a formula


def test_business_settings(api: Api) -> None:
    assert api.get("/business").json()["auto_calling"] is False
    reply = api.send("PUT", "/business", {"agent_name": "Priya", "auto_calling": True})
    assert reply.status_code == 200, reply.text
    assert (reply.json()["agent_name"], reply.json()["auto_calling"]) == ("Priya", True)
    assert api.send("PUT", "/business", {"logo": "javascript:alert(1)"}).status_code == 422
