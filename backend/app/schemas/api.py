from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime

from app.core.auth import Role
from app.domain.agents import Agent, AgentDraft
from app.domain.appointments import Language, Source, Status
from app.domain.outcomes import Resolution
from app.domain.phone import PhoneSettings
from app.domain.scripts import ScriptKind
from app.domain.sectors import Day, Faq, Retries, Service
from app.domain.sectors import Spoken as ScriptText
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


class SectorChange(_Request):
    """Only what is given changes."""

    enabled: bool | None = None
    business: str | None = Field(default=None, min_length=1, max_length=120)
    place: str | None = Field(default=None, max_length=300)
    lead_hours: int | None = None
    booking_hours: tuple[int, int] | None = None
    open_days: tuple[Day, ...] | None = None
    calling_hours: tuple[int, int] | None = None
    calling_days: tuple[Day, ...] | None = None
    retries: Retries | None = None
    identity_check: bool | None = None
    languages: tuple[Language, ...] | None = None
    staff: tuple[str, ...] | None = None
    scripts: dict[ScriptKind, ScriptText] | None = None
    services: tuple[Service, ...] | None = None
    faqs: tuple[Faq, ...] | None = None


class Question(_Request):
    sector: str
    question: str = Field(min_length=1, max_length=500)


class AnswerTest(BaseModel):
    answer: str | None
    source: str | None


class DocumentView(BaseModel):
    id: str
    sector: str
    name: str
    enabled: bool
    uploaded_at: datetime
    characters: int


class DocumentSwitch(_Request):
    enabled: bool


class BusinessChange(_Request):
    agent_name: str | None = None
    voice_speed: float | None = None
    auto_calling: bool | None = None
    max_concurrent_calls: int | None = None
    daily_call_cap: int | None = None
    brand_colour: str | None = None
    logo: str | None = None


class CustomerChange(_Request):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    language: Language | None = None


class Reschedule(_Request):
    start: NaiveDatetime


class NewCall(_Request):
    appointment_id: str


class Spoken(_Request):
    text: str = Field(min_length=1, max_length=500)


class LiveCallView(BaseModel):
    id: str
    appointment_id: str
    sector: str
    name: str
    service: str
    started_at: datetime
    stage: str
    ended: bool
    transcript: list[tuple[str, str]]


class CallDesk(BaseModel):
    live: list[LiveCallView]
    queue: list[AppointmentView]
    auto_calling: bool
    simulated: bool


class ImportRow(_Request):
    uid: str = Field(min_length=1, max_length=200)
    source: Source
    name: str = Field(max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    service: str = Field(min_length=1, max_length=120)
    staff: str = Field(default="", max_length=120)
    start: NaiveDatetime | None = None
    time_zone: str
    minutes: int = Field(gt=0, le=MAX_MINUTES)
    flags: list[str] = Field(default_factory=list)
    can_import: bool = False


class ImportRequest(_Request):
    rows: list[ImportRow] = Field(max_length=500)
    sector: str


class ImportResult(BaseModel):
    added: int
    updated: int
    skipped: int


class SignInConfig(BaseModel):
    mode: Literal["dev", "entra"]
    tenant_id: str | None = None
    client_id: str | None = None


class VoiceView(BaseModel):
    id: str
    name: str
    accent: str
    style: str


class PresetView(BaseModel):
    id: str
    title: str
    agent: AgentDraft


class AgentList(BaseModel):
    agents: list[Agent]
    outgoing: str | None
    incoming: str | None
    voices: dict[str, list[VoiceView]]
    presets: list[PresetView]
    capabilities: list[str]
    ai_help: bool
    model: str  # the Azure deployment every agent uses


class Assignments(BaseModel):
    outgoing: str | None
    incoming: str | None


class DraftRequest(BaseModel):
    description: str = Field(min_length=3, max_length=500)


class DraftSuggestion(BaseModel):
    name: str
    description: str
    role: str
    objective: str
    greeting: str
    instructions: str


class ImproveRequest(BaseModel):
    instructions: str = Field(min_length=1, max_length=8000)
    request: str = Field(min_length=1, max_length=500)


class Instructions(BaseModel):
    instructions: str


class VoiceSample(BaseModel):
    voice: str
    text: str = Field(default="", max_length=200)


class ExtractedText(BaseModel):
    name: str
    text: str


class PhoneView(BaseModel):
    settings: PhoneSettings
    provider: Literal["twilio", "plivo"]
    account_ready: bool
    account_id: str  # only its last characters
    public_url: str
    public_ok: bool
    real_calls: bool
    env_number: str
    env_forward_to: str
    env_sector: str


class AccountNumberView(BaseModel):
    number: str
    app: str
    answer_url: str
    connected: bool


class ConnectNumber(BaseModel):
    number: str
