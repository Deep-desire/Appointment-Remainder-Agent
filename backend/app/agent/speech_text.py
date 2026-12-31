"""Dates and times as a person would say them."""

from datetime import datetime
from zoneinfo import ZoneInfo

_EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EN_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
_HI_DAYS = ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार")
_HI_MONTHS = (
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर",
    "अक्टूबर", "नवंबर", "दिसंबर",
)  # fmt: skip


def say_date(at: datetime, zone: ZoneInfo, language: str) -> str:
    local = at.astimezone(zone)
    if language == "hi-IN":
        return f"{_HI_DAYS[local.weekday()]}, {local.day} {_HI_MONTHS[local.month - 1]}"
    return f"{_EN_DAYS[local.weekday()]}, {local.day} {_EN_MONTHS[local.month - 1]}"


def say_time(at: datetime, zone: ZoneInfo, language: str) -> str:
    local = at.astimezone(zone)
    hour = local.hour % 12 or 12
    clock = f"{hour}:{local.minute:02d}" if local.minute else str(hour)
    if language != "hi-IN":
        return f"{clock} {'AM' if local.hour < 12 else 'PM'}"
    part = (
        "सुबह"
        if local.hour < 12
        else "दोपहर"
        if local.hour < 16
        else "शाम"
        if local.hour < 20
        else "रात"
    )
    return f"{part} {clock} बजे"
