"""What placing calls needs from the rest of the application."""

from typing import Any, Protocol

from app.domain.agents import AgentBook
from app.domain.booking import BookingService
from app.domain.business import BusinessSettings
from app.domain.knowledge import Document
from app.domain.optout import OptOutRegistry
from app.domain.phone import PhoneSettings
from app.domain.sectors import SectorConfig
from app.workers.sync import SyncStore


class CallStore(SyncStore, OptOutRegistry, Protocol):
    async def put_item(self, kind: str, ident: str, value: dict[str, Any]) -> None: ...

    async def list_items(self, kind: str) -> list[dict[str, Any]]: ...


class CallData(Protocol):
    @property
    def store(self) -> CallStore: ...

    @property
    def bookings(self) -> BookingService: ...

    @property
    def sectors(self) -> dict[str, SectorConfig]: ...

    async def load(self) -> None: ...

    async def business(self) -> BusinessSettings: ...

    async def agents(self) -> AgentBook: ...

    async def phone(self) -> PhoneSettings: ...

    async def documents(self, sector: str) -> list[Document]: ...
