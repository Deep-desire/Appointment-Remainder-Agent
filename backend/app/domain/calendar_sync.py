"""Turning calendar events into bookings.

A booking's ID and its event's ID come from each other, so neither side is copied twice. The
booking remembers the time the calendar last had: a difference in the event means it moved in
the calendar, a difference in the booking means it moved in the app.
"""

import hashlib
import html
import re
from datetime import datetime, timedelta
from typing import Literal

from app.domain.appointments import (
    Actor,
    Appointment,
    Customer,
    Record,
    Source,
    Status,
    UtcDatetime,
    staff_key,
)
from app.domain.booking import BookingError, BookingService
from app.domain.phones import normalise_phone
from app.domain.sectors import SectorConfig
from app.domain.storage import BookingStore, Conflict, SlotTaken

Change = Literal["added", "updated", "cancelled", "skipped"]

# Events this recent are imported too, so that the calendar in the app matches.
LOOK_BACK = timedelta(days=7)

_PHONE = re.compile(r"\+?\d[\d ()-]{8,16}\d")
_STAFF = re.compile(r"^\s*with:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
_SEPARATORS = re.compile(r"\s+(?:-|\u2013|\u2014|with|for)\s+|:\s+")


class CalendarEvent(Record):
    id: str
    version: str  # changes whenever the event changes
    cancelled: bool = False
    title: str = ""
    description: str = ""
    start: UtcDatetime | None = None  # None for an all-day event
    minutes: int = 0
    guest_name: str = ""
    guest_email: str = ""


# Marks events this app created. Their IDs spell out the booking's ID in hex, which Google
# accepts (letters a to v and digits).
_OURS = "ara"
_REMOVED = "removed"


def event_id_for(appointment_id: str) -> str:
    return _OURS + appointment_id.encode().hex()


def booking_id(event_id: str) -> str:
    if event_id.startswith(_OURS):
        try:
            found = bytes.fromhex(event_id.removeprefix(_OURS)).decode()
        except (ValueError, UnicodeDecodeError):
            found = ""
        if found.startswith("apt_"):
            return found
    return "apt_g_" + hashlib.sha256(event_id.encode()).hexdigest()[:20]


def push_needed(
    booking: Appointment, now: datetime
) -> Literal["insert", "update", "delete"] | None:
    """What the calendar is missing about this booking."""
    if booking.calendar_time == _REMOVED:
        return None
    if booking.status is Status.CANCELLED:
        return "delete" if booking.calendar_time else None
    if booking.calendar_time is None:
        made_up = booking.id.startswith("apt_sample_")
        return "insert" if booking.start_utc > now and not made_up else None
    changed = booking.calendar_time != _time(booking.start_utc, booking.minutes)
    return "update" if changed else None


def pushed(booking: Appointment, event_id: str, *, removed: bool = False) -> Appointment:
    """The booking, noting that the calendar now matches it."""
    time = _REMOVED if removed else _time(booking.start_utc, booking.minutes)
    return booking.model_copy(update={"calendar_event_id": event_id, "calendar_time": time})


def _plain(text: str) -> str:
    """Google descriptions may be HTML."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _phone(event: CalendarEvent) -> str | None:
    for text in (_plain(event.description), event.title):
        if found := _PHONE.search(text):
            return normalise_phone(found[0])
    return None


def _time(start: datetime | None, minutes: int) -> str:
    return f"{start.isoformat() if start else ''}|{minutes}"


def _service_and_name(event: CalendarEvent, sector: SectorConfig) -> tuple[str, str]:
    title = event.title.strip()
    known = next((s.name for s in sector.services if s.name.casefold() in title.casefold()), None)
    rest = [
        part
        for part in _SEPARATORS.split(title)
        if part and not (known and known.casefold() in part.casefold())
    ]
    name = event.guest_name or (rest[0] if known and rest else title) or "Unknown guest"
    return known or title[:120] or "Appointment", name[:120]


async def apply_event(
    event: CalendarEvent,
    *,
    bookings: BookingService,
    store: BookingStore,
    sector: SectorConfig,
    tenant_id: str,
    time_zone: str,
    now: datetime,
) -> Change:
    ident = booking_id(event.id)
    key = f"gcal:{ident}:{event.version}"
    existing = await store.get_appointment(ident)
    try:
        if existing:
            return await _change(event, existing, bookings, store, key, now)
        if event.cancelled or event.start is None or event.start < now - LOOK_BACK:
            return "skipped"
        service, name = _service_and_name(event, sector)
        staff = _STAFF.search(_plain(event.description))
        staff_name = staff[1][:80] if staff else None
        customer = Customer(
            id=ident.replace("apt_", "cus_"),
            tenant_id=tenant_id,
            name=name,
            phone=_phone(event),
            email=event.guest_email.lower() or None,
        )
        await store.save_customer(customer)
        await bookings.create(
            Appointment(
                id=ident,
                tenant_id=tenant_id,
                sector=sector.sector,
                customer_id=customer.id,
                staff_id=staff_key(staff_name),
                staff_name=staff_name,
                service=service,
                start_utc=event.start,
                time_zone=time_zone,
                minutes=event.minutes,
                source=Source.GOOGLE,
                calendar_time=_time(event.start, event.minutes),
                calendar_event_id=event.id,
            ),
            actor=Actor.SYSTEM,
            key=key,
            past_ok=True,
        )
        return "added"
    except (BookingError, SlotTaken, Conflict):
        return "skipped"


async def _change(
    event: CalendarEvent,
    booking: Appointment,
    bookings: BookingService,
    store: BookingStore,
    key: str,
    now: datetime,
) -> Change:
    if booking.status is Status.CANCELLED:
        return "skipped"
    if event.cancelled:
        if booking.start_utc <= now:
            return "skipped"
        await bookings.cancel(
            booking.id, actor=Actor.SYSTEM, key=key, reason="Removed from Google Calendar"
        )
        return "cancelled"

    changed = False
    customer = await store.get_customer(booking.customer_id)
    if customer and not customer.phone and (phone := _phone(event)):
        await store.save_customer(customer.model_copy(update={"phone": phone}))
        await bookings.replan(booking.id)
        changed = True
    if event.start and _time(event.start, event.minutes) != booking.calendar_time:
        await bookings.edit(
            booking.id,
            actor=Actor.SYSTEM,
            key=key,
            start=event.start,
            minutes=event.minutes,
            calendar_time=_time(event.start, event.minutes),
        )
        changed = True
    return "updated" if changed else "skipped"
