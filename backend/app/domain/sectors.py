"""One engine, six configurations. There is no sector-specific code."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.appointments import Language
from app.domain.booking import SectorRules
from app.domain.scheduling import CallRules
from app.domain.scripts import SCRIPT_KINDS, ScriptKind, unknown_variables
from app.domain.slots import MAX_MINUTES, BookingHours

Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NUMBER: dict[Day, int] = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
}  # fmt: skip


class _Part(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Spoken(_Part):
    """One line of speech in both languages."""

    en: str = Field(min_length=1, max_length=800)
    hi: str = Field(min_length=1, max_length=800)


class Service(_Part):
    name: str = Field(min_length=1)
    minutes: int = Field(gt=0, le=MAX_MINUTES)
    prep: Spoken


class Faq(_Part):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1, max_length=600)


class Retries(_Part):
    max: int
    wait_minutes: int


class SectorConfig(_Part):
    sector: str
    label: str
    about: str
    person: str
    staff_label: str
    health: bool
    business: str
    place: str
    at_home: bool = False
    lead_hours: int
    booking_hours: tuple[int, int]
    open_days: tuple[Day, ...] = Field(min_length=1)
    calling_hours: tuple[int, int]
    calling_days: tuple[Day, ...] = Field(min_length=1)
    retries: Retries
    identity_check: bool
    languages: tuple[Language, ...] = Field(min_length=1)
    scripts: dict[ScriptKind, Spoken]
    services: tuple[Service, ...]
    faqs: tuple[Faq, ...]
    staff: tuple[str, ...] = ()
    enabled: bool = True  # an off sector is hidden and never called

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.health and not self.identity_check:
            raise ValueError("identity check is always on in health sectors")
        missing = [kind for kind in SCRIPT_KINDS if kind not in self.scripts]
        if missing:
            raise ValueError("missing scripts: " + ", ".join(missing))
        unknown = [
            v for s in self.scripts.values() for t in (s.en, s.hi) for v in unknown_variables(t)
        ]
        if unknown:
            raise ValueError("unknown variables in scripts: " + ", ".join(unknown))
        opens, closes = self.booking_hours
        if not 0 <= opens < closes <= 24:
            raise ValueError("booking must close after it opens")
        self.rules()  # CallRules checks the calling values
        return self

    def rules(self) -> SectorRules:
        calls_from, calls_to = self.calling_hours
        return SectorRules(
            calls=CallRules(
                lead_hours=self.lead_hours,
                calls_from=calls_from,
                calls_to=calls_to,
                days=frozenset(DAY_NUMBER[d] for d in self.calling_days),
                max_tries=self.retries.max,
                retry_wait_minutes=self.retries.wait_minutes,
            ),
            booking=BookingHours(
                opens=self.booking_hours[0],
                closes=self.booking_hours[1],
                days=frozenset(DAY_NUMBER[d] for d in self.open_days),
            ),
        )
