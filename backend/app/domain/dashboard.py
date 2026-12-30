"""The numbers on the dashboard."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.appointments import Appointment, Status

_SETTLED = (Status.CONFIRMED, Status.RESCHEDULED)
UNASSIGNED = "Not assigned"


@dataclass(frozen=True)
class Load:
    name: str
    total: int
    settled: int


def count_upcoming(appointments: Sequence[Appointment], now: datetime) -> dict[str, int]:
    upcoming = [a for a in appointments if a.start_utc > now]

    def of(*statuses: Status) -> int:
        return sum(a.status in statuses for a in upcoming)

    return {
        "upcoming": sum(a.status is not Status.CANCELLED for a in upcoming),
        "confirmed": of(Status.CONFIRMED),
        "rescheduled": of(Status.RESCHEDULED),
        "cancelled": of(Status.CANCELLED),
        "to_reach": of(Status.PENDING, Status.NO_ANSWER),
    }


def load_for_week(
    appointments: Sequence[Appointment], now: datetime, *, by_staff: bool
) -> list[Load]:
    """Bookings of the next seven days, busiest first."""
    groups: dict[str, list[Appointment]] = {}
    for item in appointments:
        if item.status is Status.CANCELLED or not now < item.start_utc < now + timedelta(days=7):
            continue
        name = (item.staff_name or UNASSIGNED) if by_staff else item.service
        groups.setdefault(name, []).append(item)
    loads = [
        Load(name, len(items), sum(i.status in _SETTLED for i in items))
        for name, items in groups.items()
    ]
    return sorted(loads, key=lambda load: (-load.total, load.name))
