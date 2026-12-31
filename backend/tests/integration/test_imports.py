"""Bringing bookings in from Excel, CSV and .ics files, with a preview first."""

from datetime import datetime, timedelta
from io import BytesIO
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.core.config import load_settings
from app.main import create_app
from tests.integration.test_api import Api

DAY = (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=5)).date()
CSV = (
    "Name,Phone,Email,Service,Dentist,Date,Time,Minutes\n"
    f"Asha,98765 43210,asha@example.com,Teeth cleaning,Dr A,{DAY:%d/%m/%Y},11:00,30\n"
    f"Ravi,,ravi@example.com,Dental check-up,,{DAY:%Y-%m-%d},3:30 PM,\n"
    "Old,9000000001,,Teeth cleaning,,01/01/2020,10:00,30\n"
    "Bad,9000000002,,Teeth cleaning,,someday,,30\n"
)


@pytest.fixture
def api() -> Api:
    return Api(TestClient(create_app(load_settings(app_env="dev", mock_mode=True))))


def preview(api: Api, name: str, data: bytes) -> Any:
    return api.client.post(
        "/imports/preview",
        headers=api.auth,
        data={"sector": "dental"},
        files={"file": (name, data)},
    )


def commit(api: Api, rows: list[dict[str, Any]]) -> Any:
    return api.send("POST", "/imports", {"sector": "dental", "rows": rows}).json()


def test_the_preview_flags_what_is_wrong(api: Api) -> None:
    reply = preview(api, "b.csv", CSV.encode())
    assert reply.status_code == 200, reply.text
    rows = reply.json()
    assert [r["flags"] for r in rows] == [
        [],
        ["Phone missing"],
        ["In the past"],
        ["Date cannot be read"],
    ]
    assert [r["can_import"] for r in rows] == [True, True, False, False]
    assert rows[1]["start"] == f"{DAY}T15:30:00" and rows[1]["minutes"] == 30
    assert api.get("/appointments?sector=dental").json() == []  # nothing saved yet


def test_importing_adds_once(api: Api) -> None:
    rows = preview(api, "b.csv", CSV.encode()).json()
    assert commit(api, rows) == {"added": 2, "updated": 0, "skipped": 2}
    again = preview(api, "b.csv", CSV.encode()).json()
    assert "Already imported" in again[0]["flags"]
    assert commit(api, again)["added"] == 0
    listed = api.get("/appointments?sector=dental").json()
    assert {(a["name"], a["source"]) for a in listed} == {("Asha", "csv"), ("Ravi", "csv")}


def test_a_phone_number_is_found_by_email(api: Api) -> None:
    api.book(phone="9111111111", email="ravi@example.com", staff="Dr. Z")
    row = preview(api, "b.csv", CSV.encode()).json()[1]
    assert row["phone"] == "+919111111111" and row["flags"] == []


def test_reads_excel(api: Api) -> None:
    book = Workbook()
    assert book.active is not None
    book.active.append(["Customer name", "Mobile", "Service", "Start"])
    book.active.append(
        ["Meena", 9876500000, "Teeth cleaning", datetime(DAY.year, DAY.month, DAY.day, 12)]
    )
    out = BytesIO()
    book.save(out)
    (row,) = preview(api, "b.xlsx", out.getvalue()).json()
    assert (row["name"], row["phone"], row["can_import"]) == ("Meena", "+919876500000", True)


def ics(hour: int) -> bytes:
    stamp = f"{DAY:%Y%m%d}T{hour:02d}0000"
    end = f"{DAY:%Y%m%d}T{hour + 1:02d}0000"
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:x\nBEGIN:VEVENT\nUID:event-1\n"
        f"SUMMARY:Teeth cleaning - Kiran\nDTSTART;TZID=Asia/Kolkata:{stamp}\n"
        f"DTEND;TZID=Asia/Kolkata:{end}\nDESCRIPTION:Phone: 98765 11111\nEND:VEVENT\n"
        "END:VCALENDAR\n"
    ).encode()


def test_an_ics_event_that_moved_updates_its_booking(api: Api) -> None:
    commit(api, preview(api, "c.ics", ics(11)).json())
    (row,) = preview(api, "c.ics", ics(14)).json()
    assert row["flags"] == ["Time changed"]
    assert commit(api, [row]) == {"added": 0, "updated": 1, "skipped": 0}
    (booking,) = api.get("/appointments?sector=dental").json()
    assert (booking["name"], booking["start_utc"]) == ("Kiran", f"{DAY}T08:30:00Z")


@pytest.mark.parametrize(("name", "data"), [("x.pdf", b"%PDF"), ("x.csv", b""), ("x.xlsx", b"no")])
def test_refuses_files_it_cannot_use(api: Api, name: str, data: bytes) -> None:
    assert preview(api, name, data).status_code == 422
