from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain.slots import BookingHours, free_slots, lock_ids, offer_two

IST = ZoneInfo("Asia/Kolkata")


def ist(day: int, hour: int, minute: int = 0) -> datetime:
    """January 2027: the 4th is a Monday, the 10th a Sunday."""
    return datetime(2027, 1, day, hour, minute, tzinfo=IST)


HOURS = BookingHours(opens=10, closes=13, days=frozenset({0, 1, 2, 3, 4, 5}))


def test_one_lock_per_quarter_hour_named_in_utc() -> None:
    assert lock_ids("stf_1", ist(4, 10), 30) == [
        "lock_stf_1_20270104T0430Z",
        "lock_stf_1_20270104T0445Z",
    ]


def test_overlapping_bookings_share_a_lock_even_off_the_quarter() -> None:
    assert set(lock_ids("s", ist(4, 10), 30)) & set(lock_ids("s", ist(4, 10, 20), 15))


def test_back_to_back_bookings_share_none() -> None:
    assert not set(lock_ids("s", ist(4, 10), 30)) & set(lock_ids("s", ist(4, 10, 30), 30))


def test_the_same_instant_gives_the_same_locks_in_any_time_zone() -> None:
    assert lock_ids("s", ist(4, 10), 30) == lock_ids("s", ist(4, 10).astimezone(UTC), 30)


def test_unassigned_bookings_take_no_lock() -> None:
    assert lock_ids(None, ist(4, 10), 30) == []


@pytest.mark.parametrize("minutes", [0, -15, 601])
def test_length_is_limited_so_one_batch_can_hold_the_locks(minutes: int) -> None:
    with pytest.raises(ValueError):
        lock_ids("s", ist(4, 10), minutes)


def test_free_slots_stay_inside_booking_hours_and_open_days() -> None:
    found = free_slots(60, HOURS, IST, busy=[], not_before=ist(9, 11, 45))
    assert found[:3] == [ist(9, 12), ist(11, 10), ist(11, 10, 30)]
    assert all(t.weekday() != 6 and 10 <= t.hour < 13 for t in found)


def test_free_slots_skip_busy_time_and_excluded_starts() -> None:
    busy = [(ist(4, 10, 30), ist(4, 11, 30))]
    found = free_slots(30, HOURS, IST, busy=busy, not_before=ist(4, 9), exclude={ist(4, 10)})
    assert found[:2] == [ist(4, 11, 30), ist(4, 12)]


def test_search_ends_after_three_weeks() -> None:
    found = free_slots(30, HOURS, IST, busy=[], not_before=ist(4, 0))
    assert max(found) - ist(4, 0) < timedelta(days=21)


def test_two_offers_are_on_different_days_when_possible() -> None:
    assert offer_two([ist(4, 10), ist(4, 11), ist(5, 10)]) == [ist(4, 10), ist(5, 10)]
    assert offer_two([ist(4, 10), ist(4, 10, 30), ist(4, 12)]) == [ist(4, 10), ist(4, 12)]
    assert offer_two([ist(4, 10)]) == [ist(4, 10)]
    assert offer_two([]) == []


def test_already_offered_times_are_not_offered_again() -> None:
    assert offer_two([ist(4, 10), ist(5, 10), ist(6, 10)], skip={ist(4, 10)}) == [
        ist(5, 10),
        ist(6, 10),
    ]
