from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime

from app.core.auth import Role
from app.domain.appointments import Source, Status
from app.domain.outcomes import Resolution
from app.domain.slots import MAX_MINUTES


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginRequest(_Request):
    email: str = Field(pattern=r"^\S+@\S+\.\S+$", max_length=200)
    role: Role = Role.ADMIN


class Me(BaseModel):
    email: str
    role: Role


class Session(Me):
    token: str


class NewAppointment(_Request):
    sector: str
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    service: str = Field(min_length=1, max_length=120)
    staff: str = Field(default="", max_length=120)
    start: NaiveDatetime  # wall-clock time of the business
    minutes: int = Field(gt=0, le=MAX_MINUTES)


class AppointmentEdit(_Request):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, min_length=1, max_length=120)
    staff: str | None = Field(default=None, max_length=120)
    start: NaiveDatetime | None = None
    minutes: int | None = Field(default=None, gt=0, le=MAX_MINUTES)


class CancelRequest(_Request):
    reason: str = Field(default="", max_length=300)


class FollowUpRequest(_Request):
    resolution: Resolution


class HistoryEntry(BaseModel):
    at: datetime
    actor: str
    text: str


class AppointmentView(BaseModel):
    id: str
    sector: str
    name: str
    phone: str | None
    email: str | None
    service: str
    staff: str | None
    start_utc: datetime
    time_zone: str
    minutes: int
    status: Status
    source: Source
    next_call_at_utc: datetime | None
    team_reason: str | None
    phone_is_wrong: bool
    opted_out: bool
    history: list[HistoryEntry]


class Counts(BaseModel):
    upcoming: int
    confirmed: int
    rescheduled: int
    cancelled: int
    to_reach: int
    needs_team: int


class Load(BaseModel):
    name: str
    total: int
    settled: int  # confirmed or rescheduled


class Dashboard(BaseModel):
    counts: Counts
    needs_team: list[AppointmentView]
    next_calls: list[AppointmentView]
    upcoming: list[AppointmentView]
    staff_load: list[Load]
    service_load: list[Load]
    period: Literal["next_7_days"] = "next_7_days"


class ConnectCalendar(_Request):
    sector: str


class SignInLink(BaseModel):
    url: str


class GoogleStatus(BaseModel):
    connected: bool
    missing: list[str]
    sector: str | None = None
    synced_at: datetime | None = None
    added: int = 0
    updated: int = 0
    cancelled: int = 0
    skipped: int = 0
    sent: int = 0
    write_back: bool = False
    error: str | None = None


class CalendarSettings(_Request):
    write_back: bool
