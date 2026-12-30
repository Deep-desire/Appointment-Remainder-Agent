"""When a reminder call may and should be made."""

from collections.abc import Collection
from datetime import datetime, time, timedelta
from enum import StrEnum
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.appointments import Appointment, Customer, Status

# A call planned for after closing is made this long before the window ends.
LAST_CALL_MARGIN = timedelta(minutes=30)
# A weekly pattern repeats within eight days.
SEARCH_DAYS = 8


class CallRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lead_hours: int = Field(gt=0, le=168)
    calls_from: int = Field(ge=0, le=23)
    calls_to: int = Field(ge=1, le=24)  # exclusive
    days: frozenset[int] = Field(min_length=1)  # Monday is 0
    max_tries: int = Field(ge=1, le=10)
    retry_wait_minutes: int = Field(ge=5)

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if self.calls_to <= self.calls_from:
            raise ValueError("calls must end after they start")
        if not self.days <= set(range(7)):
            raise ValueError("days run from 0 (Monday) to 6 (Sunday)")
        return self


class DialBlock(StrEnum):
    OPTED_OUT = "opted_out"
    NO_PHONE = "no_phone"
    OUTSIDE_CALLING_TIME = "outside_calling_time"
    NOT_A_TEST_NUMBER = "not_a_test_number"


def _window(
    at: datetime, offset: int, rules: CallRules, zone: ZoneInfo
) -> tuple[datetime, datetime]:
    """Opening and closing moments of the day `offset` days from `at`."""
    day = at.astimezone(zone).date() + timedelta(days=offset)
    midnight = datetime.combine(day, time(), zone)
    return (
        midnight + timedelta(hours=rules.calls_from),
        midnight + timedelta(hours=rules.calls_to),
    )


def is_calling_time(at: datetime, rules: CallRules, zone: ZoneInfo) -> bool:
    opens, closes = _window(at, 0, rules, zone)
    return opens.weekday() in rules.days and opens <= at < closes


def _latest_allowed(at: datetime, rules: CallRules, zone: ZoneInfo) -> datetime | None:
    """The allowed moment at `at`, or else the nearest one before it."""
    if is_calling_time(at, rules, zone):
        return at
    for offset in range(0, -SEARCH_DAYS, -1):
        opens, closes = _window(at, offset, rules, zone)
        moment = max(opens, closes - LAST_CALL_MARGIN)
        if opens.weekday() in rules.days and moment < at:
            return moment
    return None


def _earliest_allowed(at: datetime, rules: CallRules, zone: ZoneInfo) -> datetime | None:
    """The allowed moment at `at`, or else the nearest one after it."""
    if is_calling_time(at, rules, zone):
        return at
    for offset in range(SEARCH_DAYS):
        opens, _ = _window(at, offset, rules, zone)
        if opens.weekday() in rules.days and opens >= at:
            return opens
    return None


def next_call_at(
    appointment: Appointment, customer: Customer, rules: CallRules, now: datetime
) -> datetime | None:
    """When the agent should next ring about this booking, or None if it should not.

    A returned time is always a calling time before the booking. A time equal to `now`
    means the call is due.
    """
    start, zone = appointment.start_utc, appointment.zone
    if not customer.phone or customer.phone_is_wrong or start <= now:
        return None

    if appointment.status is Status.NO_ANSWER:
        if appointment.attempts >= rules.max_tries or appointment.last_call_at is None:
            return None
        wanted = appointment.last_call_at + timedelta(minutes=rules.retry_wait_minutes)
    elif appointment.status in (Status.PENDING, Status.RESCHEDULED):
        # Plan backwards from the booking, so that the call is never later than the lead time.
        planned = _latest_allowed(start - timedelta(hours=rules.lead_hours), rules, zone)
        if planned is None:
            return None
        if appointment.moved_at and planned <= appointment.moved_at:
            return None  # the customer has only just agreed this time
        wanted = planned
    else:
        return None

    moment = _earliest_allowed(max(wanted, now), rules, zone)
    return moment if moment and moment < start else None


def dial_blocker(
    *,
    phone: str | None,
    rules: CallRules,
    zone: ZoneInfo,
    now: datetime,
    opted_out: bool,
    real_call: bool,
    production: bool,
    allowed_numbers: Collection[str],
) -> DialBlock | None:
    """The last check before the phone provider is asked to dial."""
    if opted_out:
        return DialBlock.OPTED_OUT
    if not phone:
        return DialBlock.NO_PHONE
    if not is_calling_time(now, rules, zone):
        return DialBlock.OUTSIDE_CALLING_TIME
    if real_call and not production and phone not in allowed_numbers:
        return DialBlock.NOT_A_TEST_NUMBER
    return None
