"""Google sign-in and the events of the user's own calendar, over Google's REST API.

https://developers.google.com/identity/protocols/oauth2/web-server
https://developers.google.com/workspace/calendar/api/guides/sync
https://developers.google.com/workspace/calendar/api/v3/reference/events
"""

from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode

import httpx2

from app.domain.calendar_sync import CalendarEvent
from app.domain.slots import MAX_MINUTES

SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (an address, not a secret)
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
# Birthdays, focus time, out of office and working location are not bookings.
BOOKABLE = ("default", "fromGmail")

# Tests put a stand-in for Google here.
TRANSPORT: httpx2.AsyncBaseTransport | None = None


class GoogleError(Exception):
    pass


class SignInExpired(GoogleError):
    def __init__(self) -> None:
        super().__init__("Google sign-in has ended. Connect again.")


class SyncTokenExpired(GoogleError):
    pass


def _event(item: dict[str, Any]) -> CalendarEvent:
    ident, version = item["id"], item.get("updated") or item.get("etag") or ""
    if item.get("status") == "cancelled":
        return CalendarEvent(id=ident, version=version or "cancelled", cancelled=True)
    start = item.get("start", {}).get("dateTime")
    end = item.get("end", {}).get("dateTime")
    begins = datetime.fromisoformat(start) if start else None
    minutes = int((datetime.fromisoformat(end) - begins).total_seconds() // 60) if begins else 0
    guest: dict[str, str] = next(
        (a for a in item.get("attendees", []) if not a.get("self") and not a.get("resource")), {}
    )
    return CalendarEvent(
        id=ident,
        version=version,
        title=item.get("summary", ""),
        description=item.get("description", ""),
        start=begins,
        minutes=min(max(minutes, 1), MAX_MINUTES) if begins else 0,
        guest_name=guest.get("displayName", ""),
        guest_email=guest.get("email", ""),
    )


def _reason(response: httpx2.Response) -> str:
    try:
        error = response.json()["error"]
        return str(error["message"] if isinstance(error, dict) else error)[:300]
    except (ValueError, KeyError, TypeError):
        return f"status {response.status_code}"


class GoogleCalendar:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str) -> None:
        self._id = client_id
        self._secret = client_secret
        self._redirect = redirect_uri

    def sign_in_url(self, state: str) -> str:
        query = {
            "client_id": self._id,
            "redirect_uri": self._redirect,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",  # so that a refresh token is returned
            "prompt": "consent",  # also on connecting a second time
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(query)}"

    async def _send(self, method: str, url: str, **options: Any) -> httpx2.Response:
        try:
            async with httpx2.AsyncClient(transport=TRANSPORT, timeout=20) as client:
                return await client.request(method, url, **options)
        except httpx2.HTTPError as error:
            raise GoogleError(f"Google cannot be reached ({type(error).__name__}).") from None

    async def _token(self, **form: str) -> dict[str, Any]:
        response = await self._send(
            "POST",
            TOKEN_URL,
            data={"client_id": self._id, "client_secret": self._secret, **form},
        )
        if response.status_code != 200:
            reason = _reason(response)
            if reason == "invalid_grant":
                raise SignInExpired()
            raise GoogleError(f"Google refused the sign-in: {reason}")
        body: dict[str, Any] = response.json()
        return body

    async def exchange_code(self, code: str) -> str:
        """The refresh token for the code that Google sent back."""
        body = await self._token(
            code=code, redirect_uri=self._redirect, grant_type="authorization_code"
        )
        if not body.get("refresh_token"):
            raise GoogleError("Google gave no lasting sign-in. Connect again.")
        return str(body["refresh_token"])

    async def access_token(self, refresh_token: str) -> str:
        body = await self._token(refresh_token=refresh_token, grant_type="refresh_token")
        return str(body["access_token"])

    async def events(
        self, access_token: str, *, sync_token: str | None, since: datetime
    ) -> tuple[list[CalendarEvent], str]:
        """Changes since `sync_token`, or without one every event ending after `since`."""
        query = {"singleEvents": "true", "maxResults": "250"}
        if sync_token:
            query["syncToken"] = sync_token
        else:
            query.update(timeMin=since.isoformat(), showDeleted="true")
        found: list[CalendarEvent] = []
        for _ in range(20):  # recurring events can run for years
            response = await self._send(
                "GET",
                EVENTS_URL,
                params=query,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code == 410:
                raise SyncTokenExpired()
            if response.status_code != 200:
                raise GoogleError(f"Google Calendar refused: {_reason(response)}")
            body = response.json()
            found += [
                _event(item)
                for item in body.get("items", [])
                if item.get("status") == "cancelled" or item.get("eventType", "default") in BOOKABLE
            ]
            if not body.get("nextPageToken"):
                return found, str(body.get("nextSyncToken", ""))
            query["pageToken"] = body["nextPageToken"]
        return found, ""

    async def _write(
        self, method: str, access_token: str, event_id: str = "", **body: Any
    ) -> httpx2.Response:
        return await self._send(
            method,
            f"{EVENTS_URL}/{quote(event_id, safe='')}" if event_id else EVENTS_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            **body,
        )

    async def insert(self, access_token: str, event: dict[str, Any]) -> None:
        response = await self._write("POST", access_token, json=event)
        if response.status_code == 409:  # sent before, but the app did not record it
            await self.patch(access_token, event["id"], {**event, "status": "confirmed"})
        elif response.status_code != 200:
            raise GoogleError(f"Google Calendar refused: {_reason(response)}")

    async def patch(self, access_token: str, event_id: str, changes: dict[str, Any]) -> bool:
        """False if the event is no longer there."""
        response = await self._write("PATCH", access_token, event_id, json=changes)
        if response.status_code in (404, 410):
            return False
        if response.status_code != 200:
            raise GoogleError(f"Google Calendar refused: {_reason(response)}")
        return True

    async def delete(self, access_token: str, event_id: str) -> None:
        response = await self._write("DELETE", access_token, event_id)
        if response.status_code not in (200, 204, 404, 410):
            raise GoogleError(f"Google Calendar refused: {_reason(response)}")

    async def revoke(self, token: str) -> None:
        await self._send("POST", REVOKE_URL, data={"token": token})
