"""What the domain needs from storage. `repositories` provides it."""

from collections.abc import Collection
from datetime import datetime
from typing import Protocol

from app.domain.appointments import Appointment, Customer


class SlotTaken(Exception):
    """Another booking holds part of this staff member's time."""


class Conflict(Exception):
    """The booking changed since it was read."""


class BookingStore(Protocol):
    async def get_appointment(self, appointment_id: str) -> Appointment | None: ...

    async def get_customer(self, customer_id: str) -> Customer | None: ...

    async def save_customer(self, customer: Customer) -> None: ...

    async def list_appointments(self, sector: str) -> list[Appointment]: ...

    async def appointments_for_staff(
        self, staff_id: str, start: datetime, end: datetime
    ) -> list[Appointment]:
        """Bookings of one staff member that overlap the period."""
        ...

    async def commit(
        self, appointment: Appointment, *, take: Collection[str], release: Collection[str]
    ) -> Appointment:
        """Save the booking and its slot locks together, or nothing at all.

        Raises SlotTaken if a lock in `take` is held by another booking, and Conflict if
        `appointment.version` is not the stored version. Returns the saved booking.
        """
        ...
