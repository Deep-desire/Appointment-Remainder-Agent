"""Twilio: placing and ending calls. Audio arrives separately, on /media."""

import asyncio
import logging
from typing import Any

from twilio.base.exceptions import TwilioException
from twilio.rest import Client

from app.core.config import Settings
from app.telephony.base import TelephonyError

logger = logging.getLogger(__name__)

MAX_CALL_SECONDS = 600


def twilio_client(settings: Settings) -> Client:
    token = settings.twilio_auth_token
    return Client(settings.twilio_account_sid, token.get_secret_value() if token else None)


class TwilioTelephony:
    real = True

    def __init__(self, client: Any, from_number: str, public_url: str) -> None:
        self._client = client
        self._from = from_number
        self._public = public_url.rstrip("/")
        self._sids: dict[str, str] = {}

    async def dial(
        self, call_id: str, number: str, *, caller_id: str | None = None, ring_seconds: int = 30
    ) -> None:
        try:
            # The library is blocking.
            made = await asyncio.to_thread(
                self._client.calls.create,
                to=number,
                from_=caller_id or self._from,
                url=f"{self._public}/webhooks/twilio/voice/{call_id}",
                status_callback=f"{self._public}/webhooks/twilio/status/{call_id}",
                status_callback_event=["completed"],
                machine_detection="Enable",
                timeout=ring_seconds,
                time_limit=MAX_CALL_SECONDS,
            )
        except (TwilioException, OSError) as error:
            # Twilio's message can repeat the number; the type is enough for the log.
            logger.warning("Twilio refused call %s: %s", call_id, type(error).__name__)
            raise TelephonyError("The phone provider could not place the call.") from None
        self._sids[call_id] = made.sid

    async def hangup(self, call_id: str) -> None:
        sid = self._sids.pop(call_id, None)
        if not sid:
            return
        try:
            await asyncio.to_thread(self._client.calls(sid).update, status="completed")
        except (TwilioException, OSError) as error:  # usually: it had already ended
            logger.info("Call %s was not hung up: %s", call_id, type(error).__name__)
