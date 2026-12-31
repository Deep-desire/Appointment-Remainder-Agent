"""Plivo: placing and ending calls. Audio arrives separately, on /media/plivo."""

import asyncio
import logging
from typing import Any

import plivo
from plivo.exceptions import PlivoRestError

from app.core.config import Settings
from app.telephony.base import TelephonyError

logger = logging.getLogger(__name__)

MAX_CALL_SECONDS = 600


def plivo_client(settings: Settings) -> Any:
    token = settings.plivo_auth_token
    return plivo.RestClient(settings.plivo_auth_id, token.get_secret_value() if token else None)


class PlivoTelephony:
    real = True

    def __init__(self, client: Any, from_number: str, public_url: str) -> None:
        self._client = client
        self._from = from_number
        self._public = public_url.rstrip("/")
        self._requests: dict[str, str] = {}  # placed, not yet answered
        self._calls: dict[str, str] = {}  # answered: call ID -> Plivo's CallUUID

    async def dial(
        self, call_id: str, number: str, *, caller_id: str | None = None, ring_seconds: int = 30
    ) -> None:
        base = f"{self._public}/webhooks/plivo"
        try:
            # The library is blocking.
            made = await asyncio.to_thread(
                self._client.calls.create,
                from_=caller_id or self._from,
                to_=number,
                answer_url=f"{base}/answer/{call_id}",
                answer_method="POST",
                hangup_url=f"{base}/hangup/{call_id}",
                ring_timeout=ring_seconds,
                time_limit=MAX_CALL_SECONDS,
                machine_detection="true",
                machine_detection_url=f"{base}/machine/{call_id}",
            )
        except (PlivoRestError, OSError) as error:
            # Plivo's message can repeat the number; the type is enough for the log.
            logger.warning("Plivo refused call %s: %s", call_id, type(error).__name__)
            raise TelephonyError("The phone provider could not place the call.") from None
        self._requests[call_id] = made.request_uuid

    def answered(self, call_id: str, call_uuid: str) -> None:
        self._calls[call_id] = call_uuid

    def was_answered(self, call_id: str) -> bool:
        return call_id in self._calls

    async def hangup(self, call_id: str) -> None:
        uuid = self._calls.pop(call_id, None)
        request = self._requests.pop(call_id, None)
        try:
            if uuid:
                await asyncio.to_thread(self._client.calls.delete, uuid)
            elif request:
                await asyncio.to_thread(self._client.calls.cancel, request)
        except (PlivoRestError, OSError) as error:  # usually: it had already ended
            logger.info("Call %s was not hung up: %s", call_id, type(error).__name__)
