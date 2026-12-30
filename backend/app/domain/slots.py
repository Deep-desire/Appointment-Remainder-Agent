"""Slot locks and free times. No two bookings may hold the same staff member at once."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

BLOCK_MINUTES = 15
# 40 blocks. A move deletes and creates that many in one Cosmos batch, limited to 100 operations.
MAX_MINUTES = 600
SLOT_STEP = timedelta(minutes=30)
SEARCH_DAYS = 21


@dataclass(frozen=True)
class BookingHours:
    opens: int
    closes: int
    days: frozenset[int]  # Monday is 0

    def contains(self, start: datetime, minutes: int, zone: ZoneInfo) -> bool:
        local = start.astimezone(zone)
        opening = datetime.combine(local.date(), time(), zone) + timedelta(hours=self.opens)
        closing = datetime.combine(local.date(), time(), zone) + timedelta(hours=self.closes)
        return (
            local.weekday() in self.days
            and opening <= local
            and local + timedelta(minutes=minutes) <= closing
        )


def lock_ids(staff_id: str | None, start: datetime, minutes: int) -> list[str]:
    """Fixed IDs, one per 15-minute block the booking touches.

    Creating a document whose ID exists fails, which is what prevents double booking.
    """
    if not 0 < minutes <= MAX_MINUTES:
        raise ValueError(f"A booking must last between 1 and {MAX_MINUTES} minutes.")
    if staff_id is None:
        return []
    begin = start.astimezone(UTC)
    end = begin + timedelta(minutes=minutes)
    block = begin.replace(
        minute=begin.minute - begin.minute % BLOCK_MINUTES, second=0, microsecond=0
    )
    ids = []
    while block < end:
        ids.append(f"lock_{staff_id}_{block:%Y%m%dT%H%MZ}")
        block += timedelta(minutes=BLOCK_MINUTES)
    return ids


def free_slots(
    minutes: int,
    hours: BookingHours,
    zone: ZoneInfo,
    *,
    busy: Iterable[tuple[datetime, datetime]],
    not_before: datetime,
    exclude: Collection[datetime] = (),
) -> list[datetime]:
    """Free start times for one staff member, earliest first, within three weeks."""
    taken = list(busy)
    length = timedelta(minutes=minutes)
    first_day = not_before.astimezone(zone).date()
    found = []
    for offset in range(SEARCH_DAYS):
        midnight = datetime.combine(first_day + timedelta(days=offset), time(), zone)
        start = midnight + timedelta(hours=hours.opens)
        while start + length <= midnight + timedelta(hours=hours.closes):
            if (
                start.weekday() in hours.days
                and start >= not_before
                and start not in exclude
                and not any(begin < start + length and end > start for begin, end in taken)
            ):
                found.append(start)
            start += SLOT_STEP
    return found


def offer_two(slots: Sequence[datetime], *, skip: Collection[datetime] = ()) -> list[datetime]:
    """Two choices: on different days if possible, otherwise well apart."""
    left = [s for s in slots if s not in skip]
    if len(left) < 2:
        return left
    first = left[0]
    second = next(
        (s for s in left if s.date() != first.date()),
        next((s for s in left if s - first >= timedelta(hours=2)), left[1]),
    )
    return [first, second]
