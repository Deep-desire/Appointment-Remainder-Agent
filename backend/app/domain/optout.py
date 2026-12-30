"""Opt-out belongs to the phone number, so it covers every present and future booking."""

from datetime import datetime
from typing import Protocol


class OptOutRegistry(Protocol):
    """Numbers are in the form made by `phones.normalise_phone`. There is no way to remove one."""

    async def add(self, phone: str, at: datetime) -> None: ...

    async def is_opted_out(self, phone: str) -> bool: ...
