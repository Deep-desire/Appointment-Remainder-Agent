"""Test data. January 2027: the 4th is a Monday, the 10th a Sunday."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domain.appointments import Appointment, Customer
from app.domain.scheduling import CallRules

IST = ZoneInfo("Asia/Kolkata")
RULES = CallRules(
    lead_hours=24,
    calls_from=10,
    calls_to=19,
    days=frozenset({0, 1, 2, 3, 4, 5}),
    max_tries=3,
    retry_wait_minutes=60,
)


def ist(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=IST)


def appointment(**changes: Any) -> Appointment:
    values: dict[str, Any] = {
        "id": "apt_1",
        "tenant_id": "client1",
        "sector": "dental",
        "customer_id": "cus_1",
        "staff_id": "stf_1",
        "service": "Teeth cleaning",
        "start_utc": ist(5, 14),
        "time_zone": "Asia/Kolkata",
        "minutes": 30,
    }
    return Appointment(**{**values, **changes})


def customer(**changes: Any) -> Customer:
    values: dict[str, Any] = {
        "id": "cus_1",
        "tenant_id": "client1",
        "name": "Test Person",
        "phone": "+919000000001",
    }
    return Customer(**{**values, **changes})
