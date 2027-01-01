import asyncio
from datetime import datetime

import pytest

from app.domain.appointments import Actor, Status
from app.domain.booking import BookingError, BookingService, SectorRules
from app.domain.outcomes import CallResult, Outcome, Resolution
from app.domain.slots import BookingHours
from app.domain.storage import Conflict, SlotTaken
from app.repositories.memory import MemoryStore
from tests.factories import RULES, appointment, customer, ist

HOURS = BookingHours(opens=10, closes=19, days=frozenset({0, 1, 2, 3, 4, 5}))
NOW = ist(4, 11)


class Setup:
    def __init__(self, now: datetime = NOW) -> None:
        self.store = MemoryStore()
        self.now = now
        self.service = BookingService(
            self.store,
            self.store,
            rules_for=lambda sector: SectorRules(calls=RULES, booking=HOURS),
            clock=lambda: self.now,
        )

    async def book(self, id: str = "apt_1", **changes: object):  # type: ignore[no-untyped-def]
        await self.store.save_customer(customer())
        item = appointment(id=id, **changes)
        return await self.service.create(item, actor=Actor.STAFF, key=f"create-{id}")


async def test_booking_takes_the_slot_and_plans_the_reminder() -> None:
    setup = Setup()
    saved = await setup.book(start_utc=ist(6, 14))
    assert saved.next_call_at_utc == ist(5, 14)
    assert saved.history[-1].actor is Actor.STAFF


async def test_two_bookings_cannot_take_the_same_staff_slot() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    with pytest.raises(SlotTaken):
        await setup.book("b", start_utc=ist(6, 14, 15))
    assert await setup.store.get_appointment("b") is None
    await setup.book("c", start_utc=ist(6, 14), staff_id="stf_2")


async def test_a_past_time_cannot_be_booked() -> None:
    with pytest.raises(BookingError):
        await Setup().book(start_utc=ist(4, 10))


async def test_a_move_frees_the_old_slot_and_takes_the_new_one() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    moved = await setup.service.reschedule("a", ist(6, 14, 15), actor=Actor.AGENT, key="k1")
    assert (moved.status, moved.start_utc) == (Status.RESCHEDULED, ist(6, 14, 15))
    await setup.book("b", start_utc=ist(6, 13, 45))  # part of the old slot is free again


async def test_a_failed_move_changes_nothing() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.book("b", start_utc=ist(6, 16))
    with pytest.raises(SlotTaken):
        await setup.service.reschedule("a", ist(6, 16), actor=Actor.AGENT, key="k1")
    kept = await setup.store.get_appointment("a")
    assert kept is not None and (kept.status, kept.start_utc) == (Status.PENDING, ist(6, 14))
    with pytest.raises(SlotTaken):
        await setup.book("c", start_utc=ist(6, 14))


async def test_only_one_of_two_simultaneous_moves_gets_the_slot() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.book("b", start_utc=ist(6, 15))
    results = await asyncio.gather(
        setup.service.reschedule("a", ist(7, 10), actor=Actor.AGENT, key="1"),
        setup.service.reschedule("b", ist(7, 10), actor=Actor.AGENT, key="2"),
        return_exceptions=True,
    )
    assert sum(isinstance(r, SlotTaken) for r in results) == 1


async def test_a_retried_write_is_applied_once() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    first = await setup.service.reschedule("a", ist(7, 14), actor=Actor.AGENT, key="same")
    again = await setup.service.reschedule("a", ist(7, 14), actor=Actor.AGENT, key="same")
    assert again == first
    assert await setup.book("a", start_utc=ist(6, 14)) == first  # the create, retried


async def test_an_id_cannot_be_reused_by_a_different_create() -> None:
    setup = Setup()
    await setup.book("a")
    with pytest.raises(BookingError):
        await setup.service.create(appointment(id="a"), actor=Actor.STAFF, key="other")


async def test_a_stale_copy_cannot_overwrite_a_newer_one() -> None:
    setup = Setup()
    old = await setup.book("a")
    await setup.service.confirm("a", actor=Actor.STAFF, key="k")
    with pytest.raises(Conflict):
        await setup.store.commit(old, take=[], release=[])


@pytest.mark.parametrize(
    "when",
    [ist(10, 11), ist(6, 9), ist(6, 18, 45), ist(4, 11, 15)],  # Sunday, early, late, too soon
)
async def test_the_agent_stays_inside_booking_rules(when: datetime) -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    with pytest.raises(BookingError):
        await setup.service.reschedule("a", when, actor=Actor.AGENT, key="k")


async def test_staff_may_book_outside_those_hours_and_the_customer_is_told_again() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    moved = await setup.service.reschedule("a", ist(10, 11), actor=Actor.STAFF, key="k")
    assert moved.status is Status.PENDING
    assert moved.next_call_at_utc == ist(9, 11)


async def test_cancelling_frees_the_slot_and_is_final() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    done = await setup.service.cancel("a", actor=Actor.AGENT, key="k", reason="Travelling")
    assert (done.status, done.cancel_reason) == (Status.CANCELLED, "Travelling")
    assert done.next_call_at_utc is None
    await setup.book("b", start_utc=ist(6, 14))
    with pytest.raises(BookingError):
        await setup.service.confirm("a", actor=Actor.AGENT, key="k2")
    with pytest.raises(BookingError):
        await setup.service.reschedule("a", ist(7, 14), actor=Actor.STAFF, key="k3")


async def test_free_times_skip_busy_ones_and_give_30_minutes_notice() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.book("b", start_utc=ist(4, 14))
    free = await setup.service.free_times("a")
    assert free[0] == ist(4, 11, 30)  # it is 11:00
    assert ist(6, 14) not in free


async def test_opting_out_blocks_the_number_for_every_booking() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    result = CallResult(outcome=Outcome.OPTED_OUT)
    done = await setup.service.record_call("a", result, key="call-1")
    assert done.next_call_at_utc is None
    later = await setup.book("b", start_utc=ist(8, 14))
    assert later.next_call_at_utc is None
    assert await setup.store.is_opted_out("+919000000001")


async def test_a_wrong_number_is_not_rung_again() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.service.record_call("a", CallResult(outcome=Outcome.WRONG_NUMBER), key="c")
    later = await setup.service.create(
        appointment(id="b", start_utc=ist(8, 14)), actor=Actor.STAFF, key="b"
    )
    assert later.next_call_at_utc is None
    person = await setup.store.get_customer("cus_1")
    assert person is not None and person.phone_is_wrong


async def test_a_call_result_is_recorded_once() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    result = CallResult(outcome=Outcome.NO_ANSWER)
    await setup.service.record_call("a", result, key="c1")
    again = await setup.service.record_call("a", result, key="c1")
    assert again.attempts == 1
    assert again.next_call_at_utc == ist(4, 12)


async def test_cancelling_through_a_follow_up_frees_the_slot() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.service.record_call("a", CallResult(outcome=Outcome.CALLBACK_NEEDED), key="c")
    done = await setup.service.close_follow_up("a", Resolution.CANCELLED, key="f")
    assert done.status is Status.CANCELLED
    await setup.book("b", start_utc=ist(6, 14))


async def test_an_edit_changes_details_and_moves_the_locks() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    edited = await setup.service.edit(
        "a", actor=Actor.STAFF, key="e", service="Check-up", start=ist(6, 16), minutes=60
    )
    assert (edited.service, edited.minutes, edited.status) == ("Check-up", 60, Status.PENDING)
    await setup.book("b", start_utc=ist(6, 14))
    with pytest.raises(SlotTaken):
        await setup.book("c", start_utc=ist(6, 16, 30))


async def test_an_edit_without_a_new_time_keeps_the_status() -> None:
    setup = Setup()
    await setup.book("a", start_utc=ist(6, 14))
    await setup.service.confirm("a", actor=Actor.STAFF, key="k")
    edited = await setup.service.edit("a", actor=Actor.STAFF, key="e", service="Check-up")
    assert edited.status is Status.CONFIRMED
