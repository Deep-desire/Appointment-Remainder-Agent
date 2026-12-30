"""How Google Calendar events become and change bookings."""

import re
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.sector_config import load_sectors
from app.domain.appointments import Actor, Source, Status
from app.domain.booking import BookingService
from app.domain.calendar_sync import (
    CalendarEvent,
    apply_event,
    booking_id,
    event_id_for,
    push_needed,
    pushed,
)
from app.repositories.memory import MemoryStore
from tests.factories import appointment, ist

SECTOR = load_sectors()["dental"]
NOW = ist(4, 9)


def event(**changes: Any) -> CalendarEvent:
    values: dict[str, Any] = {
        "id": "ev1",
        "version": "v1",
        "title": "test 1",
        "start": ist(5, 10),
        "minutes": 60,
    }
    return CalendarEvent(**{**values, **changes})


class World:
    def __init__(self) -> None:
        self.store = MemoryStore()
        self.bookings = BookingService(
            self.store, self.store, rules_for=lambda _: SECTOR.rules(), clock=lambda: NOW
        )

    async def apply(self, item: CalendarEvent, now: datetime = NOW) -> str:
        return await apply_event(
            item,
            bookings=self.bookings,
            store=self.store,
            sector=SECTOR,
            tenant_id="client1",
            time_zone="Asia/Kolkata",
            now=now,
        )

    async def booking(self, event_id: str = "ev1") -> Any:
        return await self.store.get_appointment(booking_id(event_id))

    async def customer(self) -> Any:
        return await self.store.get_customer((await self.booking()).customer_id)


async def test_a_new_event_becomes_a_booking() -> None:
    world = World()
    assert await world.apply(event()) == "added"
    booking = await world.booking()
    assert (booking.source, booking.sector, booking.minutes) == (Source.GOOGLE, "dental", 60)
    assert booking.start_utc == ist(5, 10)
    assert (await world.customer()).name == "test 1"
    assert (await world.customer()).phone is None


async def test_reads_phone_staff_service_and_guest() -> None:
    world = World()
    await world.apply(
        event(
            title="Teeth cleaning - Asha Rao",
            description="Phone: 98765 43210<br>With: Dr. A",
            guest_email="Asha@Example.com",
        )
    )
    booking, person = await world.booking(), await world.customer()
    assert (booking.service, booking.staff_name) == ("Teeth cleaning", "Dr. A")
    assert (person.name, person.phone, person.email) == (
        "Asha Rao",
        "+919876543210",
        "asha@example.com",
    )
    assert booking.next_call_at_utc is not None


async def test_the_same_event_is_never_added_twice() -> None:
    world = World()
    await world.apply(event())
    assert await world.apply(event()) == "skipped"
    assert len(await world.store.list_appointments("dental")) == 1


async def test_an_event_from_the_last_week_is_shown_but_never_called() -> None:
    world = World()
    result = await world.apply(event(start=ist(4, 8), description="Phone 98765 43210"))
    assert result == "added"
    assert (await world.booking()).next_call_at_utc is None


async def test_skips_old_all_day_and_removed_unknown_events() -> None:
    world = World()
    assert await world.apply(event(start=ist(4, 9) - timedelta(days=8))) == "skipped"
    assert await world.apply(event(start=None, minutes=0)) == "skipped"
    assert await world.apply(CalendarEvent(id="gone", version="v", cancelled=True)) == "skipped"
    assert await world.store.list_appointments("dental") == []


async def test_a_moved_event_moves_the_booking_and_resets_the_reminder() -> None:
    world = World()
    await world.apply(event())
    await world.bookings.confirm(booking_id("ev1"), actor=Actor.STAFF, key="k1")
    assert await world.apply(event(version="v2", start=ist(6, 11), minutes=30)) == "updated"
    booking = await world.booking()
    assert (booking.start_utc, booking.minutes, booking.status) == (
        ist(6, 11),
        30,
        Status.PENDING,
    )


async def test_a_change_in_the_app_is_not_undone_by_an_unmoved_event() -> None:
    world = World()
    await world.apply(event())
    await world.bookings.edit(
        booking_id("ev1"),
        actor=Actor.STAFF,
        key="k1",
        start=ist(7, 12),
    )
    assert await world.apply(event(version="v2", title="renamed")) == "skipped"
    assert (await world.booking()).start_utc == ist(7, 12)


async def test_a_phone_number_added_later_is_picked_up() -> None:
    world = World()
    await world.apply(event())
    result = await world.apply(event(version="v2", description="Phone +91 98765 43210"))
    assert result == "updated"
    assert (await world.customer()).phone == "+919876543210"
    assert (await world.booking()).next_call_at_utc is not None


async def test_a_deleted_event_cancels_the_booking() -> None:
    world = World()
    await world.apply(event())
    gone = CalendarEvent(id="ev1", version="v2", cancelled=True)
    assert await world.apply(gone) == "cancelled"
    assert (await world.booking()).status is Status.CANCELLED
    assert await world.apply(gone) == "skipped"
    assert await world.apply(event(version="v3", start=ist(6, 11))) == "skipped"


async def test_a_busy_staff_member_keeps_one_booking() -> None:
    world = World()
    await world.apply(event(description="With: Dr. A"))
    assert await world.apply(event(id="ev2", description="With: Dr. A")) == "skipped"


def test_an_app_booking_keeps_its_id_through_the_calendar() -> None:
    ident = "apt_0123456789abcdef0123"
    event_id = event_id_for(ident)
    assert re.fullmatch(r"[a-v0-9]{5,1024}", event_id)  # what Google accepts
    assert booking_id(event_id) == ident
    assert booking_id("a-google-event").startswith("apt_g_")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, "insert"),
        ({"calendar_time": "other"}, "update"),
        ({"calendar_time": "other", "status": Status.CANCELLED}, "delete"),
        ({"status": Status.CANCELLED}, None),
        ({"start_utc": ist(3, 10)}, None),  # already past
        ({"id": "apt_sample_dental_0"}, None),  # made-up data stays out
    ],
)
def test_what_has_to_be_sent_to_the_calendar(changes: dict[str, Any], expected: str | None) -> None:
    assert push_needed(appointment(**changes), NOW) == expected


def test_nothing_is_sent_once_the_calendar_is_up_to_date() -> None:
    booking = appointment()
    assert push_needed(pushed(booking, "ev1"), NOW) is None
    cancelled = pushed(appointment(status=Status.CANCELLED), "ev1", removed=True)
    assert push_needed(cancelled, NOW) is None
