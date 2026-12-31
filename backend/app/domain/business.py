"""Settings of the business as a whole, and the audit trail."""

import re

from pydantic import Field, field_validator

from app.domain.appointments import Record, UtcDatetime

MAX_LOGO_CHARS = 300_000


class BusinessSettings(Record):
    agent_name: str = Field(default="Aryan", min_length=1, max_length=40)
    voice_speed: float = Field(default=1.0, ge=0.7, le=1.3)
    auto_calling: bool = False  # nobody is rung until someone switches this on
    max_concurrent_calls: int = Field(default=3, ge=1, le=20)
    daily_call_cap: int = Field(default=100, ge=1, le=5000)
    brand_colour: str = ""  # "#rrggbb", or empty for the sector's own
    logo: str = ""  # a PNG or JPEG data URL, or empty

    @field_validator("brand_colour")
    @classmethod
    def _colour(cls, value: str) -> str:
        if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("use a colour like #4e388a")
        return value

    @field_validator("logo")
    @classmethod
    def _image(cls, value: str) -> str:
        allowed = ("data:image/png;base64,", "data:image/jpeg;base64,")
        if value and (not value.startswith(allowed) or len(value) > MAX_LOGO_CHARS):
            raise ValueError("use a PNG or JPEG under 200 KB")
        return value


class AuditEntry(Record):
    at: UtcDatetime
    actor: str
    action: str
    target: str = ""
