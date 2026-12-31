"""What Twilio tells us about a call. Every request must carry Twilio's signature."""

import logging
from typing import Annotated
from xml.sax.saxutils import quoteattr

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from twilio.request_validator import RequestValidator

from app.core.config import Settings
from app.domain.outcomes import Outcome
from app.workers.dispatcher import CallCenter, CallRefused

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/twilio", include_in_schema=False)

_HANG_UP = '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


async def _signed_form(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    token = settings.twilio_auth_token
    form = {key: str(value) for key, value in (await request.form()).items()}
    # The address Twilio signed is the public one, not the one seen behind a proxy.
    url = settings.public_base_url.rstrip("/") + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    signature = request.headers.get("X-Twilio-Signature", "")
    if not token or not RequestValidator(token.get_secret_value()).validate(url, form, signature):
        raise HTTPException(403, "Bad signature.")
    return form


Form = Annotated[dict[str, str], Depends(_signed_form)]


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")


@router.post("/voice/{call_id}")
async def voice(call_id: str, request: Request, form: Form) -> Response:
    """The call was answered: say where its audio goes."""
    center: CallCenter = request.app.state.calls
    call = center.live.get(call_id)
    if not call:
        return _xml(_HANG_UP)
    answered_by = form.get("AnsweredBy", "")
    if answered_by.startswith("machine") or answered_by == "fax":
        await center.end(call_id, Outcome.VOICEMAIL)
        return _xml(_HANG_UP)
    settings: Settings = request.app.state.settings
    host = settings.public_base_url.rstrip("/").removeprefix("https://")
    stream = quoteattr(f"wss://{host}/media/{call_id}")
    return _xml(
        '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
        f"<Stream url={stream}>"
        f'<Parameter name="token" value={quoteattr(call.media_token or "")}/>'
        "</Stream></Connect></Response>"
    )


@router.post("/status/{call_id}", status_code=204)
async def status(call_id: str, request: Request, form: Form) -> None:
    center: CallCenter = request.app.state.calls
    state = form.get("CallStatus", "")
    if state not in ("completed", "busy", "no-answer", "failed", "canceled"):
        return
    try:
        # A number that rang out or was busy is tried again within the sector's rules.
        outcome = Outcome.NO_ANSWER if state in ("busy", "no-answer") else None
        await center.end(call_id, outcome)
    except CallRefused:  # already recorded
        logger.debug("Status for a finished call: %s", call_id)
