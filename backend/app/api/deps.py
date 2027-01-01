"""What the routes share: the data layer, idempotency keys and error messages."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.sector_config import load_sectors
from app.domain.agents import AgentBook
from app.domain.appointments import Appointment, Customer
from app.domain.booking import BookingError, BookingService
from app.domain.business import AuditEntry, BusinessSettings
from app.domain.knowledge import Document
from app.domain.optout import OptOutRegistry
from app.domain.outcomes import OutcomeError, team_reason
from app.domain.phone import PhoneSettings
from app.domain.sectors import SectorConfig
from app.domain.storage import Conflict, SlotTaken
from app.repositories.cosmos import open_cosmos
from app.repositories.memory import MemoryStore
from app.schemas.api import AppointmentView, HistoryEntry
from app.workers.sync import CalendarSync, NotReady, SyncStore

IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=4, max_length=100)]


class AppStore(SyncStore, OptOutRegistry, Protocol):
    """What the API needs from storage."""

    async def list_appointments(self, sector: str) -> list[Appointment]: ...

    async def check(self) -> None: ...

    async def get_item(self, kind: str, ident: str) -> dict[str, Any] | None: ...

    async def put_item(self, kind: str, ident: str, value: dict[str, Any]) -> None: ...

    async def delete_item(self, kind: str, ident: str) -> None: ...

    async def list_items(self, kind: str) -> list[dict[str, Any]]: ...

    async def list_customers(self) -> list[Customer]: ...

    async def delete_customer(self, customer_id: str) -> None: ...

    async def close(self) -> None: ...


@dataclass
class Data:
    store: AppStore
    bookings: BookingService
    sectors: dict[str, SectorConfig]
    calendar: CalendarSync
    defaults: dict[str, SectorConfig] = field(default_factory=dict)
    loaded: bool = False

    async def load(self) -> None:
        """Apply the changes made in Settings over the sector files. Done once."""
        if self.loaded:
            return
        for name in self.defaults:
            saved = await self.store.get_document(f"sector_{name}")
            if saved:
                self.sectors[name] = self._with(name, saved)
        self.loaded = True

    def _with(self, name: str, changes: dict[str, Any]) -> SectorConfig:
        base = self.defaults[name].model_dump(mode="json")
        scripts = {**base["scripts"], **changes.get("scripts", {})}
        return SectorConfig.model_validate({**base, **changes, "scripts": scripts})

    async def change_sector(self, name: str, changes: dict[str, Any]) -> SectorConfig:
        self.sector(name)
        saved = await self.store.get_document(f"sector_{name}") or {}
        if "scripts" in changes:
            changes = {**changes, "scripts": {**saved.get("scripts", {}), **changes["scripts"]}}
        merged = {**saved, **changes}
        updated = self._with(name, merged)  # refuses before anything is saved
        await self.store.save_document(f"sector_{name}", merged)
        self.sectors[name] = updated  # the booking rules read this same dictionary
        await self.replan(name)
        return updated

    async def restore(self, name: str, part: str) -> SectorConfig:
        self.sector(name)
        saved = await self.store.get_document(f"sector_{name}") or {}
        saved.pop(part, None)
        await self.store.save_document(f"sector_{name}", saved)
        self.sectors[name] = self._with(name, saved)
        return self.sectors[name]

    async def replan(self, sector: str) -> None:
        """Work out next calls again after the rules changed."""
        now = datetime.now(UTC)
        for item in await self.store.list_appointments(sector):
            if item.start_utc > now:
                await self.bookings.replan(item.id)

    async def replan_for(self, customer_id: str) -> None:
        now = datetime.now(UTC)
        for name in self.sectors:
            for item in await self.store.list_appointments(name):
                if item.customer_id == customer_id and item.start_utc > now:
                    await self.bookings.replan(item.id)

    async def business(self) -> BusinessSettings:
        return BusinessSettings(**(await self.store.get_document("business") or {}))

    async def agents(self) -> AgentBook:
        return AgentBook(**(await self.store.get_document("agents") or {}))

    async def phone(self) -> PhoneSettings:
        return PhoneSettings(**(await self.store.get_document("phone") or {}))

    async def documents(self, sector: str) -> list[Document]:
        found = [Document(**d) for d in await self.store.list_items("knowledge")]
        return sorted((d for d in found if d.sector == sector), key=lambda d: d.uploaded_at)

    async def record(self, actor: str, action: str, target: str = "") -> None:
        entry = AuditEntry(at=datetime.now(UTC), actor=actor, action=action, target=target)
        ident = f"audit_{uuid.uuid4().hex}"
        await self.store.put_item("audit", ident, entry.model_dump(mode="json"))

    def sector(self, name: str) -> SectorConfig:
        if name not in self.sectors:
            raise HTTPException(404, "There is no such sector.")
        return self.sectors[name]

    async def view(self, item: Appointment) -> AppointmentView:
        customer = await self.store.get_customer(item.customer_id)
        if customer is None:
            raise HTTPException(500, "A booking has lost its customer record.")
        rules = self.sector(item.sector).rules().calls
        return AppointmentView(
            id=item.id,
            sector=item.sector,
            name=customer.name,
            phone=customer.phone,
            email=customer.email,
            service=item.service,
            staff=item.staff_name,
            start_utc=item.start_utc,
            time_zone=item.time_zone,
            minutes=item.minutes,
            status=item.status,
            source=item.source,
            next_call_at_utc=item.next_call_at_utc,
            team_reason=team_reason(item, customer, rules, datetime.now(UTC)),
            phone_is_wrong=customer.phone_is_wrong,
            opted_out=bool(customer.phone) and await self.store.is_opted_out(customer.phone or ""),
            history=[HistoryEntry(**entry.model_dump()) for entry in item.history],
        )


def build_data(settings: Settings) -> Data:
    sectors = load_sectors()
    store: AppStore = open_cosmos(settings) if settings.uses_cosmos else MemoryStore()
    bookings = BookingService(
        store, store, rules_for=lambda name: sectors[name].rules(), sector_names=tuple(sectors)
    )
    calendar = CalendarSync(settings, store, bookings, sectors)
    bookings.refresh = calendar.refresh
    return Data(store, bookings, sectors, calendar, defaults=dict(sectors))


async def get_data(request: Request) -> Data:
    data: Data = request.app.state.data
    await data.load()
    return data


def add_error_handlers(app: FastAPI) -> None:
    def handler(status: int, message: str | None = None):  # type: ignore[no-untyped-def]
        async def handle(request: Request, error: Exception) -> JSONResponse:
            return JSONResponse({"detail": message or str(error)}, status)

        return handle

    taken = "That staff member is already booked then."
    app.add_exception_handler(SlotTaken, handler(409, taken))
    app.add_exception_handler(Conflict, handler(409, "This booking just changed. Try again."))
    app.add_exception_handler(BookingError, handler(422))
    app.add_exception_handler(NotReady, handler(409))
    app.add_exception_handler(OutcomeError, handler(422))
