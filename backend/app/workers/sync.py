"""Keeps bookings in step with the connected Google Calendar."""

import asyncio
import base64
import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.domain.appointments import Appointment
from app.domain.booking import BookingError, BookingService
from app.domain.calendar_sync import (
    LOOK_BACK,
    apply_event,
    booking_id,
    event_id_for,
    push_needed,
    pushed,
)
from app.domain.sectors import SectorConfig
from app.domain.storage import BookingStore, Conflict
from app.integrations.google_calendar import (
    GoogleCalendar,
    GoogleError,
    SignInExpired,
    SyncTokenExpired,
)

logger = logging.getLogger(__name__)

NAME = "google_calendar"
EVERY = timedelta(minutes=5)
# New events further ahead than this wait; the daily full read picks them up in time.
HORIZON = timedelta(days=60)
FULL_READ_EVERY = timedelta(days=1)
MIN_SECRET = 32


class SyncStore(BookingStore, Protocol):
    async def list_appointments(self, sector: str) -> list[Appointment]: ...

    async def get_document(self, name: str) -> dict[str, Any] | None: ...

    async def save_document(self, name: str, value: dict[str, Any]) -> None: ...

    async def delete_document(self, name: str) -> None: ...


class NotReady(Exception):
    """Not configured, or no calendar connected."""


def missing_settings(settings: Settings) -> list[str]:
    secret = settings.app_secret
    present = {
        "GOOGLE_CLIENT_ID": settings.google_client_id,
        "GOOGLE_CLIENT_SECRET": settings.google_client_secret,
        "GOOGLE_REDIRECT_URI": settings.google_redirect_uri,
        "APP_SECRET": secret if secret and len(secret.get_secret_value()) >= MIN_SECRET else None,
    }
    return [name for name, value in present.items() if not value]


class CalendarSync:
    def __init__(
        self,
        settings: Settings,
        store: SyncStore,
        bookings: BookingService,
        sectors: dict[str, SectorConfig],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        self._store = store
        self._bookings = bookings
        self._sectors = sectors
        self._clock = clock
        self._lock = asyncio.Lock()
        self.missing = missing_settings(settings)

    def _google(self) -> GoogleCalendar:
        settings = self._settings
        if self.missing:
            raise NotReady("Set these in backend/.env first: " + ", ".join(self.missing))
        assert settings.google_client_id and settings.google_client_secret  # noqa: S101
        assert settings.google_redirect_uri  # noqa: S101
        return GoogleCalendar(
            settings.google_client_id,
            settings.google_client_secret.get_secret_value(),
            settings.google_redirect_uri,
        )

    def _cipher(self) -> Fernet:
        """The token is stored encrypted. In Azure it belongs in Key Vault (not built)."""
        assert self._settings.app_secret  # noqa: S101
        secret = self._settings.app_secret.get_secret_value().encode()
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"google:" + secret).digest()))

    def sign_in_url(self, state: str) -> str:
        return self._google().sign_in_url(state)

    async def state(self) -> dict[str, Any] | None:
        return await self._store.get_document(NAME)

    async def connect(self, code: str, sector: str) -> None:
        refresh = await self._google().exchange_code(code)
        token = self._cipher().encrypt(refresh.encode()).decode()
        async with self._lock:
            write_back = bool((await self.state() or {}).get("write_back"))
            await self._store.save_document(
                NAME, {"token": token, "sector": sector, "write_back": write_back}
            )

    async def set_write_back(self, on: bool) -> None:
        async with self._lock:
            state = await self.state()
            if not state:
                raise NotReady("Google Calendar is not connected.")
            await self._store.save_document(NAME, {**state, "write_back": on})

    async def refresh(self) -> None:
        """Read the calendar now, before a time is offered to a caller."""
        try:
            if not self.missing and await self.state():
                logger.info("Reading Google Calendar")
                await self.sync()
                logger.info("Google Calendar read")
            else:
                logger.info("Google Calendar is not connected; using the app's bookings only")
        except Exception as error:  # better no booking than a double one
            logger.warning("Calendar check failed: %s", type(error).__name__)
            raise BookingError("The calendar could not be read.") from None

    async def send_changes(self) -> None:
        """After a change in the app. A failure is kept in the status, not raised."""
        try:
            state = None if self.missing else await self.state()
            if state and state.get("write_back"):
                await self.sync()
        except Exception as error:  # the booking is saved; the next check tries again
            logger.warning("Calendar update failed: %s", type(error).__name__)

    def _refresh_token(self, state: dict[str, Any]) -> str:
        try:
            return self._cipher().decrypt(state["token"].encode()).decode()
        except InvalidToken:  # APP_SECRET changed
            raise SignInExpired() from None

    async def sync(self) -> dict[str, Any]:
        async with self._lock:
            google = self._google()
            state = await self.state()
            if not state:
                raise NotReady("Google Calendar is not connected.")
            try:
                state = await self._read(google, state)
            except GoogleError as error:
                await self._store.save_document(NAME, {**state, "error": str(error)})
                raise
            await self._store.save_document(NAME, state)
            return state

    async def _read(self, google: GoogleCalendar, state: dict[str, Any]) -> dict[str, Any]:
        now = self._clock()
        access = await google.access_token(self._refresh_token(state))
        sync_token = state.get("sync_token")
        read_at = state.get("full_read_at")
        if not read_at or now - datetime.fromisoformat(read_at) >= FULL_READ_EVERY:
            sync_token = None
        try:
            events, next_token = await google.events(
                access, sync_token=sync_token, since=now - LOOK_BACK
            )
        except SyncTokenExpired:
            sync_token = None
            events, next_token = await google.events(access, sync_token=None, since=now - LOOK_BACK)

        counts = dict.fromkeys(("added", "updated", "cancelled", "skipped"), 0)
        sector = self._sectors[state["sector"]]
        for event in events:
            if (
                event.start
                and event.start > now + HORIZON
                and not await self._store.get_appointment(booking_id(event.id))
            ):
                continue
            change = await apply_event(
                event,
                bookings=self._bookings,
                store=self._store,
                sector=sector,
                tenant_id=self._settings.tenant_id,
                time_zone=self._settings.default_timezone,
                now=now,
            )
            counts[change] += 1
        sent, problem = 0, None
        if state.get("write_back"):
            try:
                sent = await self._push(google, access, now)
            except GoogleError as error:
                problem = str(error)  # what was read is kept
        return {
            **state,
            **counts,
            "sent": sent,
            "sync_token": next_token,
            "full_read_at": read_at if sync_token else now.isoformat(),
            "synced_at": now.isoformat(),
            "error": problem,
        }

    async def _push(self, google: GoogleCalendar, access: str, now: datetime) -> int:
        sent = 0
        for sector in self._sectors:
            for booking in await self._store.list_appointments(sector):
                action = push_needed(booking, now)
                if not action:
                    continue
                event_id = booking.calendar_event_id or event_id_for(booking.id)
                removed = action == "delete"
                if action == "insert":
                    await google.insert(access, await self._event(booking, event_id))
                elif removed:
                    await google.delete(access, event_id)
                else:
                    event = await self._event(booking, event_id)
                    times = {"start": event["start"], "end": event["end"]}
                    removed = not await google.patch(access, event_id, times)
                try:
                    await self._store.commit(
                        pushed(booking, event_id, removed=removed), take=(), release=()
                    )
                except Conflict:
                    continue  # changed meanwhile; the next check sends it
                sent += 1
        return sent

    async def _event(self, booking: Appointment, event_id: str) -> dict[str, Any]:
        customer = await self._store.get_customer(booking.customer_id)
        name = customer.name if customer else "Unknown"
        end = booking.start_utc + timedelta(minutes=booking.minutes)
        return {
            "id": event_id,
            "summary": f"{booking.service} - {name}",
            "description": f"With: {booking.staff_name}" if booking.staff_name else "",
            "start": {"dateTime": booking.start_utc.isoformat(), "timeZone": booking.time_zone},
            "end": {"dateTime": end.isoformat(), "timeZone": booking.time_zone},
        }

    async def disconnect(self) -> None:
        async with self._lock:
            state = await self.state()
            if state and not self.missing:
                try:
                    await self._google().revoke(self._refresh_token(state))
                except GoogleError:
                    logger.warning("Google was not told of the disconnection.")
            await self._store.delete_document(NAME)

    async def run(self) -> None:
        """Check every few minutes while the API is running."""
        while True:
            try:
                if not self.missing and await self.state():
                    await self.sync()
            except Exception as error:  # the loop must outlive any one failure
                logger.warning("Calendar check failed: %s", type(error).__name__)
            await asyncio.sleep(EVERY.total_seconds())
