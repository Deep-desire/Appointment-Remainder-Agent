"""In-memory storage for mock mode and tests. It keeps nothing after a restart."""

import asyncio
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from app.domain.appointments import Appointment, Customer
from app.domain.storage import Conflict, SlotTaken


class MemoryStore:
    """Implements BookingStore and OptOutRegistry."""

    def __init__(self) -> None:
        self._appointments: dict[str, Appointment] = {}
        self._customers: dict[str, Customer] = {}
        self._locks: dict[str, str] = {}  # lock ID -> appointment ID
        self._opted_out: dict[str, datetime] = {}
        self._items: dict[tuple[str, str], dict[str, Any]] = {}

    async def check(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def get_appointment(self, appointment_id: str) -> Appointment | None:
        await asyncio.sleep(0)  # yield, as a real database call would
        return self._appointments.get(appointment_id)

    async def list_appointments(self, sector: str) -> list[Appointment]:
        found = [a for a in self._appointments.values() if a.sector == sector]
        return sorted(found, key=lambda a: a.start_utc)

    async def get_customer(self, customer_id: str) -> Customer | None:
        return self._customers.get(customer_id)

    async def save_customer(self, customer: Customer) -> None:
        self._customers[customer.id] = customer

    async def appointments_for_staff(
        self, staff_id: str, start: datetime, end: datetime
    ) -> list[Appointment]:
        return [
            a
            for a in self._appointments.values()
            if a.staff_id == staff_id
            and a.start_utc < end
            and a.start_utc + timedelta(minutes=a.minutes) > start
        ]

    async def commit(
        self, appointment: Appointment, *, take: Collection[str], release: Collection[str]
    ) -> Appointment:
        # No await below: the checks and the writes happen as one step.
        stored = self._appointments.get(appointment.id)
        if appointment.version != (stored.version if stored else 0):
            raise Conflict(appointment.id)
        if any(self._locks.get(lock, appointment.id) != appointment.id for lock in take):
            raise SlotTaken(appointment.id)
        for lock in release:
            if self._locks.get(lock) == appointment.id:
                del self._locks[lock]
        self._locks.update(dict.fromkeys(take, appointment.id))
        saved = appointment.model_copy(update={"version": appointment.version + 1})
        self._appointments[appointment.id] = saved
        return saved

    async def add(self, phone: str, at: datetime) -> None:
        self._opted_out.setdefault(phone, at)

    async def is_opted_out(self, phone: str) -> bool:
        return phone in self._opted_out

    async def get_item(self, kind: str, ident: str) -> dict[str, Any] | None:
        return self._items.get((kind, ident))

    async def put_item(self, kind: str, ident: str, value: dict[str, Any]) -> None:
        self._items[kind, ident] = dict(value)

    async def delete_item(self, kind: str, ident: str) -> None:
        self._items.pop((kind, ident), None)

    async def list_items(self, kind: str) -> list[dict[str, Any]]:
        return [value for (found, _), value in self._items.items() if found == kind]

    async def get_document(self, name: str) -> dict[str, Any] | None:
        return await self.get_item("config", name)

    async def save_document(self, name: str, value: dict[str, Any]) -> None:
        await self.put_item("config", name, value)

    async def delete_document(self, name: str) -> None:
        await self.delete_item("config", name)

    async def list_customers(self) -> list[Customer]:
        return list(self._customers.values())

    async def delete_customer(self, customer_id: str) -> None:
        self._customers.pop(customer_id, None)
