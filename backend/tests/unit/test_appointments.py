from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from tests.factories import appointment, customer, ist


def test_times_are_stored_in_utc() -> None:
    stored = appointment(start_utc=ist(5, 14)).start_utc
    assert stored == datetime(2027, 1, 5, 8, 30, tzinfo=UTC)
    assert stored.tzinfo is UTC


@pytest.mark.parametrize(
    "changes",
    [
        {"start_utc": datetime(2027, 1, 5, 14)},  # no zone
        {"time_zone": "Mars/Olympus"},
        {"minutes": 0},
        {"minutes": 601},
    ],
)
def test_impossible_appointments_are_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        appointment(**changes)


def test_customer_phone_is_normalised_and_a_bad_one_dropped() -> None:
    assert customer(phone="098765 43210").phone == "+919876543210"
    assert customer(phone="abc").phone is None
