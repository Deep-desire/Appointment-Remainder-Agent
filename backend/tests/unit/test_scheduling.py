from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain.appointments import Status
from app.domain.scheduling import CallRules, DialBlock, dial_blocker, is_calling_time, next_call_at
from tests.factories import IST, RULES, appointment, customer, ist

SHORT = RULES.model_copy(update={"lead_hours": 4})
EARLIER = datetime(2026, 12, 1, tzinfo=UTC)


def planned(
    start: datetime, *, rules: CallRules = RULES, now: datetime = EARLIER, **changes: Any
) -> datetime | None:
    return next_call_at(appointment(start_utc=start, **changes), customer(), rules, now)


@pytest.mark.parametrize(
    ("start", "rules", "expected"),
    [
        (ist(5, 14), RULES, ist(4, 14)),  # one day before
        (ist(5, 15), SHORT, ist(5, 11)),  # four hours before
        (ist(11, 14), RULES, ist(9, 18, 30)),  # Sunday: back to Saturday
        (ist(5, 10), SHORT, ist(4, 18, 30)),  # 06:00: the evening before
        (ist(5, 12), SHORT, ist(4, 18, 30)),  # 08:00: never later than planned
        (ist(5, 23), SHORT, ist(5, 18, 30)),  # 19:00: calls have closed
        (ist(11, 11), SHORT, ist(9, 18, 30)),  # Monday morning: skip Sunday
        (ist(5, 14), SHORT, ist(5, 10)),  # exactly at opening
    ],
)
def test_first_reminder(start: datetime, rules: CallRules, expected: datetime) -> None:
    assert planned(start, rules=rules) == expected


@pytest.mark.parametrize(
    ("start", "now", "expected"),
    [
        (ist(5, 14), ist(5, 11), ist(5, 11)),  # added late: due now
        (ist(5, 14), ist(4, 22), ist(5, 10)),  # added at night: at opening
        (ist(5, 9), ist(4, 22), None),  # no calling time left
        (ist(11, 9), ist(10, 12), None),  # only Sunday left
        (ist(5, 14), ist(5, 15), None),  # already started
    ],
)
def test_reminder_when_the_planned_time_has_passed(
    start: datetime, now: datetime, expected: datetime | None
) -> None:
    assert planned(start, now=now) == expected


@pytest.mark.parametrize("status", [Status.CONFIRMED, Status.CANCELLED, Status.NEEDS_TEAM])
def test_settled_bookings_get_no_call(status: Status) -> None:
    assert planned(ist(5, 14), status=status) is None


@pytest.mark.parametrize("changes", [{"phone": None}, {"phone_is_wrong": True}])
def test_no_call_without_a_usable_number(changes: dict[str, object]) -> None:
    assert next_call_at(appointment(), customer(**changes), RULES, EARLIER) is None


def test_no_new_reminder_right_after_the_customer_moved_it() -> None:
    moved: dict[str, Any] = {"status": Status.RESCHEDULED, "moved_at": ist(4, 15)}
    assert planned(ist(5, 14), now=ist(4, 15), **moved) is None
    assert planned(ist(7, 14), now=ist(4, 15), **moved) == ist(6, 14)


@pytest.mark.parametrize(
    ("last_call", "expected"),
    [
        (ist(4, 11), ist(4, 12)),  # one hour later
        (ist(4, 18, 30), ist(5, 10)),  # next morning
        (ist(9, 18, 30), ist(11, 10)),  # over Sunday
    ],
)
def test_retry(last_call: datetime, expected: datetime) -> None:
    assert (
        planned(
            ist(12, 14), status=Status.NO_ANSWER, attempts=1, last_call_at=last_call, now=last_call
        )
        == expected
    )


def test_retries_stop_at_the_limit_or_the_booking() -> None:
    last: dict[str, Any] = {"status": Status.NO_ANSWER, "last_call_at": ist(4, 11)}
    assert planned(ist(5, 14), attempts=3, now=ist(4, 11), **last) is None
    assert planned(ist(4, 11, 45), attempts=1, now=ist(4, 11), **last) is None


def test_overdue_retry_is_due_now() -> None:
    assert planned(
        ist(8, 14), status=Status.NO_ANSWER, attempts=1, last_call_at=ist(4, 11), now=ist(5, 11)
    ) == ist(5, 11)


@pytest.mark.parametrize(
    ("at", "allowed"),
    [
        (ist(4, 9, 59), False),
        (ist(4, 10), True),
        (ist(4, 18, 59), True),
        (ist(4, 19), False),
        (ist(10, 12), False),
        (ist(4, 10).astimezone(UTC), True),
    ],
)
def test_calling_time(at: datetime, allowed: bool) -> None:
    assert is_calling_time(at, RULES, IST) is allowed


def test_calls_may_run_to_midnight() -> None:
    late = RULES.model_copy(update={"calls_to": 24})
    assert is_calling_time(ist(4, 23, 59), late, IST)
    assert not is_calling_time(ist(4, 23, 59) + timedelta(minutes=1), late, IST)


def test_calling_hours_must_end_after_they_start() -> None:
    with pytest.raises(ValueError):
        CallRules(**{**RULES.model_dump(), "calls_to": 10})


def blocker(**changes: object) -> DialBlock | None:
    values: dict[str, object] = {
        "phone": "+919000000001",
        "now": ist(4, 11),
        "opted_out": False,
        "real_call": True,
        "production": False,
        "allowed_numbers": {"+919000000001"},
    }
    values.update(changes)
    return dial_blocker(rules=RULES, zone=IST, **values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, None),
        ({"opted_out": True}, DialBlock.OPTED_OUT),
        ({"opted_out": True, "production": True, "real_call": False}, DialBlock.OPTED_OUT),
        ({"phone": None}, DialBlock.NO_PHONE),
        ({"now": ist(4, 20)}, DialBlock.OUTSIDE_CALLING_TIME),
        ({"allowed_numbers": set()}, DialBlock.NOT_A_TEST_NUMBER),
        ({"allowed_numbers": set(), "production": True}, None),
        ({"allowed_numbers": set(), "real_call": False}, None),
    ],
)
def test_what_stops_a_dial(changes: dict[str, object], expected: DialBlock | None) -> None:
    assert blocker(**changes) is expected
