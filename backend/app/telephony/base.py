"""One interface for every phone provider, so changing provider does not touch call logic."""

from typing import Protocol


class TelephonyError(Exception):
    pass


class TelephonyProvider(Protocol):
    real: bool  # True if a telephone actually rings

    async def dial(
        self, call_id: str, number: str, *, caller_id: str | None = None, ring_seconds: int = 30
    ) -> None: ...

    async def hangup(self, call_id: str) -> None: ...


class SimulatedTelephony:
    """No phone rings. A person plays the customer by typing in the Call desk."""

    real = False

    async def dial(
        self, call_id: str, number: str, *, caller_id: str | None = None, ring_seconds: int = 30
    ) -> None:
        pass

    async def hangup(self, call_id: str) -> None:
        pass
