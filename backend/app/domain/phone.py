"""The business's phone numbers: who answers each one, and how outgoing calls are placed."""

from pydantic import Field, field_validator, model_validator

from app.domain.appointments import Record
from app.domain.phones import normalise_phone

MAX_NUMBERS = 10
# `agent` values besides an agent's ID.
SAME_AS_AGENTS_PAGE = ""
STANDARD_SCRIPT = "script"


def _number(value: str) -> str:
    found = normalise_phone(value)
    if not found:
        raise ValueError(f"'{value}' is not a phone number. Write it as +<country><number>.")
    return found


class NumberSettings(Record):
    number: str
    label: str = Field("", max_length=40)
    sector: str = "dental"  # the business whose callers ring this number
    forward_to: str = ""  # a person whose phone rings first
    ring_seconds: int = Field(10, ge=5, le=60)
    answer_with_agent: bool = True
    agent: str = SAME_AS_AGENTS_PAGE

    @field_validator("number")
    @classmethod
    def _stored_number(cls, value: str) -> str:
        return _number(value)

    @field_validator("forward_to")
    @classmethod
    def _stored_forward(cls, value: str) -> str:
        return _number(value) if value.strip() else ""


class PhoneSettings(Record):
    numbers: tuple[NumberSettings, ...] = Field((), max_length=MAX_NUMBERS)
    caller_id: str = ""  # which number outgoing calls show; empty: the one in .env
    ring_timeout: int = Field(30, ge=10, le=60)

    @model_validator(mode="after")
    def _consistent(self) -> "PhoneSettings":
        own = [line.number for line in self.numbers]
        if len(set(own)) != len(own):
            raise ValueError("Each number can be added only once.")
        if self.caller_id and self.caller_id not in own:
            raise ValueError("The number for outgoing calls must be one of your numbers.")
        if any(line.forward_to in own for line in self.numbers):
            raise ValueError("A number cannot ring another of your own numbers.")
        return self

    def find(self, number: str | None) -> NumberSettings | None:
        return next((line for line in self.numbers if line.number == number), None)
