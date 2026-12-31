"""Rows of bookings out of CSV, Excel and .ics files. Judging them is the domain's job."""

import csv
import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time
from io import BytesIO, StringIO
from pathlib import PurePath
from typing import Any
from zoneinfo import ZoneInfo

from icalendar import Calendar
from openpyxl import load_workbook

from app.integrations.file_text import MAX_FILE_BYTES, UnreadableFile

MAX_ROWS = 500
# Column headings people use, mapped to ours.
_HEADINGS = {
    "name": ("name", "customer name", "patient name", "customer", "patient", "client"),
    "phone": ("phone", "mobile", "phone number", "mobile number", "contact"),
    "email": ("email", "e-mail", "email address"),
    "service": ("service", "treatment", "test", "appointment"),
    "staff": ("staff", "doctor", "dentist", "stylist", "technician", "with"),
    "date": ("date", "appointment date"),
    "time": ("time", "appointment time"),
    "start": ("start", "date and time", "datetime"),
    "minutes": ("minutes", "duration", "duration (minutes)"),
}
_DATES = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y")
_TIMES = ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p", "%I:%M%p")


@dataclass
class RawRow:
    uid: str
    name: str = ""
    phone: str = ""
    email: str = ""
    service: str = ""
    staff: str = ""
    start: datetime | None = None  # wall-clock time of the business
    minutes: int = 0
    repeats: bool = False
    stable_uid: bool = False  # the file names the event, so a moved one can be recognised


def _parse(value: str, forms: tuple[str, ...]) -> datetime | None:
    for form in forms:
        try:
            return datetime.strptime(value, form)
        except ValueError:
            continue
    return None


def _start(cells: dict[str, Any]) -> datetime | None:
    whole = cells.get("start")
    if isinstance(whole, datetime):
        return whole.replace(tzinfo=None)
    day, clock = cells.get("date") or whole, cells.get("time")
    if isinstance(day, str):
        text = " ".join(day.split())
        if not clock:  # one column holding both
            for d in _DATES:
                for t in _TIMES:
                    if found := _parse(text, (f"{d} {t}",)):
                        return found
            return None
        day = _parse(text, _DATES)
    if isinstance(clock, str):
        found = _parse(clock.strip().upper(), _TIMES)
        clock = found.time() if found else None
    if isinstance(clock, datetime):
        clock = clock.time()
    if not isinstance(day, date) or not isinstance(clock, time):
        return None
    return datetime.combine(day.date() if isinstance(day, datetime) else day, clock)


def _text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def _row(cells: dict[str, Any]) -> RawRow:
    values = {k: _text(cells.get(k)) for k in ("name", "phone", "email", "service", "staff")}
    start = _start(cells)
    minutes = _text(cells.get("minutes"))
    key = "|".join([values["name"], values["phone"], values["email"], values["service"]])
    key = f"{key}|{start.isoformat() if start else ''}".casefold()
    return RawRow(
        uid=hashlib.sha256(key.encode()).hexdigest()[:24],
        start=start,
        minutes=int(minutes) if minutes.isdigit() else 0,
        name=values["name"],
        phone=values["phone"],
        email=values["email"],
        service=values["service"],
        staff=values["staff"],
    )


def _table(rows: list[list[Any]]) -> list[RawRow]:
    if not rows:
        return []
    known = {word: field for field, words in _HEADINGS.items() for word in words}
    columns = [known.get(_text(h).casefold()) for h in rows[0]]
    if "name" not in columns:
        raise UnreadableFile("The first row needs headings, including Name.")
    found = []
    for row in rows[1:]:
        if any(_text(c) for c in row):
            found.append(_row({col: cell for col, cell in zip(columns, row, strict=False) if col}))
    return found


def _ics(data: bytes, zone: ZoneInfo) -> list[RawRow]:
    found = []
    for event in Calendar.from_ical(data).walk("VEVENT"):
        begins = event.decoded("DTSTART", None)
        ends = event.decoded("DTEND", None)
        start = None
        if isinstance(begins, datetime):
            local = begins.astimezone(zone) if begins.tzinfo else begins
            start = local.replace(tzinfo=None)
        minutes = 0
        if isinstance(begins, datetime) and isinstance(ends, datetime):
            minutes = int((ends - begins).total_seconds() // 60)
        found.append(
            RawRow(
                uid=str(event.get("UID", "")),
                name=str(event.get("SUMMARY", "")),
                service=str(event.get("SUMMARY", "")),
                staff="",
                phone=str(event.get("DESCRIPTION", "")),  # the number is looked for in this
                start=start,
                minutes=minutes,
                repeats="RRULE" in event,
                stable_uid=bool(event.get("UID")),
            )
        )
    return found


def read_rows(filename: str, data: bytes, zone: ZoneInfo) -> list[RawRow]:
    kind = PurePath(filename).suffix.lower()
    if len(data) > MAX_FILE_BYTES:
        raise UnreadableFile("The file is larger than 5 MB.")
    try:
        if kind == ".csv":
            rows = _table(list(csv.reader(StringIO(data.decode("utf-8-sig")))))
        elif kind == ".xlsx":
            sheet = load_workbook(BytesIO(data), read_only=True, data_only=True).active
            rows = _table([list(r) for r in sheet.iter_rows(values_only=True)] if sheet else [])
        elif kind == ".ics":
            rows = _ics(data, zone)
        else:
            raise UnreadableFile("Use an Excel (.xlsx), CSV or calendar (.ics) file.")
    except UnreadableFile:
        raise
    except Exception as error:  # a bad file raises many kinds of error
        raise UnreadableFile("The file could not be read.") from error
    if not rows:
        raise UnreadableFile("No bookings were found in the file.")
    if len(rows) > MAX_ROWS:
        raise UnreadableFile(f"Import at most {MAX_ROWS} rows at a time.")
    return rows
