"""Bookings and customers."""

import re
from datetime import UTC
from enum import StrEnum
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.domain.phones import normalise_phone
from app.domain.slots import MAX_MINUTES

UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
Language = Literal["hi-IN", "en-IN"]


class Status(StrEnum):
    PENDING = "pending"  # waiting for the reminder call
    CONFIRMED = "confirmed"
    RESCHEDULED = "rescheduled"
    CANCELLED = "cancelled"
    NO_ANSWER = "no_answer"
    NEEDS_TEAM = "needs_team"


class Source(StrEnum):
    MANUAL = "manual"
    GOOGLE = "google"
    EXCEL = "excel"
    CSV = "csv"
    ICS = "ics"


class Actor(StrEnum):
    AGENT = "agent"
    STAFF = "staff"
    SYSTEM = "system"


def staff_key(name: str | None) -> str | None:
    """One ID however a staff name is typed, so that locks cannot be dodged."""
    cleaned = re.sub(r"[^\w]+", "-", (name or "").casefold()).strip("-")
    return cleaned or None


class Record(BaseModel):
    """Base for stored documents. Changes are made by copying, never in place."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Activity(Record):
    at: UtcDatetime
    actor: Actor
    text: str


class Appointment(Record):
    id: str
    tenant_id: str
    sector: str
    customer_id: str
    staff_id: str | None = None
    staff_name: str | None = None
    service: str
    start_utc: UtcDatetime
    time_zone: str
    minutes: int = Field(gt=0, le=MAX_MINUTES)
    status: Status = Status.PENDING
    source: Source = Source.MANUAL
    attempts: int = 0
    last_call_at: UtcDatetime | None = None
    next_call_at_utc: UtcDatetime | None = None
    moved_at: UtcDatetime | None = None
    calendar_time: str | None = None  # start and length as the calendar last had them
    calendar_event_id: str | None = None  # set for events that began in the calendar
    follow_up_reason: str | None = None
    cancel_reason: str | None = None
    history: tuple[Activity, ...] = ()
    applied_keys: tuple[str, ...] = ()
    version: int = 0

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("unknown time zone") from None
        return value

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)


class Customer(Record):
    id: str
    tenant_id: str
    name: str
    phone: str | None = None
    email: str | None = None
    language: Language | None = None
    phone_is_wrong: bool = False

    @field_validator("phone")
    @classmethod
    def _one_form(cls, value: str | None) -> str | None:
        return normalise_phone(value)
