"""The one place where bookings change, whether a person or the agent asks.

Every write takes an idempotency key, so a retry cannot book twice. The service does not
judge whether the customer agreed: the conversation code must only call it after a clear "yes".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.domain.appointments import (
    Activity,
    Actor,
    Appointment,
    Customer,
    Status,
    staff_key,
)
from app.domain.optout import OptOutRegistry
from app.domain.outcomes import (
    CallResult,
    Outcome,
    Resolution,
    apply_outcome,
    close_follow_up,
)
from app.domain.scheduling import CallRules, next_call_at
from app.domain.slots import SEARCH_DAYS, BookingHours, free_slots, lock_ids
from app.domain.storage import BookingStore, SlotTaken

# The soonest time the agent offers or accepts.
MIN_NOTICE = timedelta(minutes=30)
# How far ahead the agent books. The calendar is not read further than this.
logger = logging.getLogger(__name__)
AHEAD = timedelta(days=60)
KEYS_KEPT = 30


class BookingError(Exception):
    pass


@dataclass(frozen=True)
class SectorRules:
    calls: CallRules
    booking: BookingHours


def _utc_now() -> datetime:
    return datetime.now(UTC)


class BookingService:
    def __init__(
        self,
        store: BookingStore,
        optouts: OptOutRegistry,
        *,
        rules_for: Callable[[str], SectorRules],
        sector_names: Collection[str] = (),
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._store = store
        self._optouts = optouts
        self._rules_for = rules_for
        self._clock = clock
        self._sector_names = tuple(sector_names)
        self._taking = asyncio.Lock()
        # Reads the connected calendar before the agent says whether a time is free.
        self.refresh: Callable[[], Awaitable[None]] | None = None

    async def create(
        self, appointment: Appointment, *, actor: Actor, key: str, past_ok: bool = False
    ) -> Appointment:
        """`past_ok` is for the calendar, which also shows what has just happened."""
        token = f"create:{key}"
        existing = await self._store.get_appointment(appointment.id)
        if existing:
            if token in existing.applied_keys:
                return existing
            raise BookingError("A booking with this ID already exists.")
        if not past_ok:
            self._require_future(appointment.start_utc)
        return await self._save(
            appointment,
            actor=actor,
            token=token,
            text="Booking added",
            take=self._locks(appointment),
        )

    async def edit(
        self,
        appointment_id: str,
        *,
        actor: Actor,
        key: str,
        service: str | None = None,
        staff: str | None = None,
        minutes: int | None = None,
        start: datetime | None = None,
        calendar_time: str | None = None,
    ) -> Appointment:
        """Staff or calendar changes. None keeps a value; an empty staff name unassigns."""
        current = await self._load(appointment_id)
        token = f"edit:{key}"
        if token in current.applied_keys:
            return current
        changes: dict[str, object] = {}
        if service is not None:
            changes["service"] = service
        if staff is not None:
            changes.update(staff_id=staff_key(staff), staff_name=staff.strip() or None)
        if minutes is not None:
            changes["minutes"] = minutes
        if calendar_time is not None:
            changes["calendar_time"] = calendar_time
        moving = start is not None and start != current.start_utc
        if moving and start is not None:
            self._require_future(start)
            changes.update(
                start_utc=start.astimezone(UTC), status=Status.PENDING, attempts=0, moved_at=None
            )
        edited = current.model_copy(update=changes)
        take: set[str] = set()
        release: set[str] = set()
        if current.status is not Status.CANCELLED:
            old, new = self._locks(current), self._locks(edited)
            take, release = new - old, old - new
        elif moving:
            raise BookingError("This booking is cancelled.")
        return await self._save(
            edited,
            actor=actor,
            token=token,
            text="Edited",
            take=take,
            release=release,
        )

    async def reschedule(
        self, appointment_id: str, start: datetime, *, actor: Actor, key: str
    ) -> Appointment:
        current = await self._load(appointment_id)
        token = f"reschedule:{key}"
        if token in current.applied_keys:
            return current
        self._require_open(current)
        self._require_future(start)
        now = self._clock()
        if actor is Actor.AGENT:
            if start < now + MIN_NOTICE:
                raise BookingError("That time is too soon.")
            hours = self._rules_for(current.sector).booking
            if not hours.contains(start, current.minutes, current.zone):
                raise BookingError("That time is outside booking hours.")

        # The customer knows a time they chose; one chosen by staff still has to be told.
        by_customer = actor is Actor.AGENT
        moved = current.model_copy(
            update={
                "start_utc": start.astimezone(UTC),
                "status": Status.RESCHEDULED if by_customer else Status.PENDING,
                "moved_at": now if by_customer else None,
                "attempts": 0,
            }
        )
        old, new = self._locks(current), self._locks(moved)
        return await self._save(
            moved,
            actor=actor,
            token=token,
            text=f"Moved from {current.start_utc.isoformat()} to {moved.start_utc.isoformat()}",
            take=new - old,
            release=old - new,
        )

    async def confirm(self, appointment_id: str, *, actor: Actor, key: str) -> Appointment:
        current = await self._load(appointment_id)
        token = f"confirm:{key}"
        if token in current.applied_keys:
            return current
        self._require_open(current)
        self._require_future(current.start_utc)
        confirmed = current.model_copy(update={"status": Status.CONFIRMED})
        return await self._save(confirmed, actor=actor, token=token, text="Confirmed")

    async def cancel(
        self, appointment_id: str, *, actor: Actor, key: str, reason: str | None = None
    ) -> Appointment:
        current = await self._load(appointment_id)
        token = f"cancel:{key}"
        if token in current.applied_keys:
            return current
        self._require_open(current)
        self._require_future(current.start_utc)
        cancelled = current.model_copy(update={"status": Status.CANCELLED, "cancel_reason": reason})
        return await self._save(
            cancelled, actor=actor, token=token, text="Cancelled", release=self._locks(current)
        )

    async def record_call(
        self, appointment_id: str, result: CallResult, *, key: str
    ) -> Appointment:
        current = await self._load(appointment_id)
        token = f"call:{key}"
        if token in current.applied_keys:
            return current
        customer = await self._customer(current)
        now = self._clock()
        updated = apply_outcome(
            current,
            result,
            at=now,
            max_tries=self._rules_for(current.sector).calls.max_tries,
        )
        # Block the number first: if saving the booking then fails, it stays blocked.
        if result.outcome is Outcome.OPTED_OUT and customer.phone:
            await self._optouts.add(customer.phone, now)
        if result.outcome is Outcome.WRONG_NUMBER:
            await self._store.save_customer(customer.model_copy(update={"phone_is_wrong": True}))
        return await self._save(
            updated, actor=Actor.AGENT, token=token, text=f"Reminder call: {result.outcome}"
        )

    async def close_follow_up(
        self, appointment_id: str, resolution: Resolution, *, key: str
    ) -> Appointment:
        """Staff only. The outcome is always their choice."""
        current = await self._load(appointment_id)
        token = f"follow_up:{key}"
        if token in current.applied_keys:
            return current
        customer = await self._customer(current)
        closed = close_follow_up(
            current,
            resolution,
            customer=customer,
            opted_out=await self._opted_out(customer),
        )
        newly_cancelled = closed.status is Status.CANCELLED and current.status is not closed.status
        return await self._save(
            closed,
            actor=Actor.STAFF,
            token=token,
            text=f"Followed up: {resolution}",
            release=self._locks(current) if newly_cancelled else set(),
        )

    async def replan(self, appointment_id: str) -> Appointment:
        """Work out the next call again after the customer's details changed."""
        current = await self._load(appointment_id)
        customer = await self._customer(current)
        planned = None
        if not await self._opted_out(customer):
            rules = self._rules_for(current.sector).calls
            planned = next_call_at(current, customer, rules, self._clock())
        updated = current.model_copy(
            update={"next_call_at_utc": planned.astimezone(UTC) if planned else None}
        )
        return await self._store.commit(updated, take=(), release=())

    async def free_times(self, appointment_id: str) -> list[datetime]:
        """Times this booking could move to, with the same staff member."""
        current = await self._load(appointment_id)
        now = self._clock()
        busy = []
        if current.staff_id:
            others = await self._store.appointments_for_staff(
                current.staff_id, now, now + timedelta(days=SEARCH_DAYS + 1)
            )
            busy = [
                (o.start_utc, o.start_utc + timedelta(minutes=o.minutes))
                for o in others
                if o.id != current.id and o.status is not Status.CANCELLED
            ]
        return free_slots(
            current.minutes,
            self._rules_for(current.sector).booking,
            current.zone,
            busy=busy,
            not_before=now + MIN_NOTICE,
            exclude={current.start_utc},
        )

    def now(self) -> datetime:
        return self._clock()

    async def is_free(
        self, sector: str, start: datetime, minutes: int, zone: ZoneInfo, staff_id: str | None
    ) -> bool:
        """Whether the agent may book this time."""
        if not self._rules_for(sector).booking.contains(start, minutes, zone):
            return False
        if not self._clock() + MIN_NOTICE <= start <= self._clock() + AHEAD:
            return False
        end = start + timedelta(minutes=minutes)
        taken = await self._taken(sector, staff_id)
        return not any(begin < end and until > start for begin, until in taken)

    async def is_open(self, sector: str, start: datetime, minutes: int, zone: ZoneInfo) -> bool:
        """Inside booking hours, whether or not someone has the time."""
        return self._rules_for(sector).booking.contains(start, minutes, zone)

    async def open_times(
        self, sector: str, day: date, minutes: int, zone: ZoneInfo, staff_id: str | None
    ) -> list[datetime]:
        """The free start times of one day."""
        now = self._clock()
        not_before = max(now + MIN_NOTICE, datetime.combine(day, time(), zone))
        if not_before.astimezone(zone).date() != day or not_before > now + AHEAD:
            return []
        found = free_slots(
            minutes,
            self._rules_for(sector).booking,
            zone,
            busy=await self._taken(sector, staff_id),
            not_before=not_before,
        )
        return [s for s in found if s.date() == day and s <= now + AHEAD]

    async def book(self, appointment: Appointment, customer: Customer, *, key: str) -> Appointment:
        """A new booking made by the agent. Raises SlotTaken if the time has gone."""
        async with self._taking:  # a booking with no staff member has no slot locks
            if not await self.is_free(
                appointment.sector,
                appointment.start_utc,
                appointment.minutes,
                appointment.zone,
                appointment.staff_id,
            ):
                raise SlotTaken(appointment.id)
            await self._store.save_customer(customer)
            return await self.create(appointment, actor=Actor.AGENT, key=key)

    async def _taken(self, sector: str, staff_id: str | None) -> list[tuple[datetime, datetime]]:
        """Booked periods. One with no staff member, as from the calendar, blocks everyone."""
        taken = []
        for name in self._sector_names or (sector,):
            for item in await self._store.list_appointments(name):
                if item.status is Status.CANCELLED:
                    continue
                if staff_id and item.staff_id and item.staff_id != staff_id:
                    continue
                end = item.start_utc + timedelta(minutes=item.minutes)
                taken.append((item.start_utc, end))
        return taken

    async def _load(self, appointment_id: str) -> Appointment:
        found = await self._store.get_appointment(appointment_id)
        if not found:
            raise BookingError("No such booking.")
        return found

    async def _customer(self, appointment: Appointment) -> Customer:
        found = await self._store.get_customer(appointment.customer_id)
        if not found:
            raise BookingError("The booking has no customer record.")
        return found

    async def _opted_out(self, customer: Customer) -> bool:
        return bool(customer.phone) and await self._optouts.is_opted_out(customer.phone or "")

    def _require_future(self, start: datetime) -> None:
        if start <= self._clock():
            raise BookingError("Choose a time in the future.")

    def _require_open(self, appointment: Appointment) -> None:
        if appointment.status is Status.CANCELLED:
            raise BookingError("This booking is cancelled.")

    def _locks(self, appointment: Appointment) -> set[str]:
        return set(lock_ids(appointment.staff_id, appointment.start_utc, appointment.minutes))

    async def _save(
        self,
        appointment: Appointment,
        *,
        actor: Actor,
        token: str,
        text: str,
        take: set[str] | None = None,
        release: set[str] | None = None,
    ) -> Appointment:
        now = self._clock()
        customer = await self._customer(appointment)
        planned = None
        if not await self._opted_out(customer):
            rules = self._rules_for(appointment.sector).calls
            planned = next_call_at(appointment, customer, rules, now)
        entry = Activity(at=now, actor=actor, text=text)
        stamped = appointment.model_copy(
            update={
                "next_call_at_utc": planned.astimezone(UTC) if planned else None,
                "history": (*appointment.history, entry),
                "applied_keys": (*appointment.applied_keys, token)[-KEYS_KEPT:],
            }
        )
        saved = await self._store.commit(stamped, take=take or set(), release=release or set())
        logger.info("Booking saved by %s: status %s", actor, saved.status)
        return saved
