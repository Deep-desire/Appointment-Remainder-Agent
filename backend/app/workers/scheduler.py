"""Which calls are due."""

from collections.abc import Iterable
from datetime import datetime

from app.domain.appointments import Appointment


def due_calls(appointments: Iterable[Appointment], now: datetime) -> list[Appointment]:
    """Bookings whose reminder time has come, the most urgent first."""
    due = [
        a
        for a in appointments
        if a.next_call_at_utc and a.next_call_at_utc <= now and a.start_utc > now
    ]
    return sorted(due, key=lambda a: a.start_utc)
