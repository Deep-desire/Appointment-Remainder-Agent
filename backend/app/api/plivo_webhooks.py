"""What Plivo tells us about calls, and what we tell Plivo to do.

Outgoing calls: /answer, /machine, /hangup. Incoming calls: the number's answer address is
/inbound, which rings the owner's mobile; /inbound/after hands an unanswered call to the agent.
Every request that reads or changes anything must carry Plivo's signature.
"""

import logging
from typing import Annotated
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from plivo.utils import validate_v3_signature

from app.core.config import Settings
from app.domain.outcomes import Outcome
from app.telephony.plivo import PlivoTelephony
from app.workers.dispatcher import CallCenter, CallRefused, LiveCall

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/plivo", include_in_schema=False)


def _xml(body: str) -> Response:
    return Response(
        f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>',
        media_type="application/xml",
    )


_HANG_UP = "<Hangup/>"


async def _signed_form(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    token = settings.plivo_auth_token
    form = {key: str(value) for key, value in (await request.form()).items()}
    # The address Plivo signed is the public one, not the one seen behind a proxy.
    url = settings.public_base_url.rstrip("/") + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    signature = request.headers.get("X-Plivo-Signature-V3", "")
    nonce = request.headers.get("X-Plivo-Signature-V3-Nonce", "")
    if not (token and signature and nonce) or not validate_v3_signature(
        "POST", url, nonce, token.get_secret_value(), signature, dict(form)
    ):
        raise HTTPException(403, "Bad signature.")
    return form


Form = Annotated[dict[str, str], Depends(_signed_form)]


def _provider(center: CallCenter) -> PlivoTelephony:
    provider = center.telephony
    assert isinstance(provider, PlivoTelephony)  # noqa: S101
    return provider


def _stream(settings: Settings, call: LiveCall) -> Response:
    host = settings.public_base_url.rstrip("/").removeprefix("https://")
    url = f"wss://{host}/media/plivo/{call.id}/{call.media_token}"
    return _xml(
        '<Stream bidirectional="true" keepCallAlive="true" '
        f'contentType="audio/x-mulaw;rate=8000">{escape(url)}</Stream>'
    )


@router.post("/answer/{call_id}")
async def answer(call_id: str, request: Request, form: Form) -> Response:
    center: CallCenter = request.app.state.calls
    call = center.live.get(call_id)
    if not call:
        return _xml(_HANG_UP)
    _provider(center).answered(call_id, form.get("CallUUID", ""))
    return _stream(request.app.state.settings, call)


@router.post("/machine/{call_id}", status_code=204)
async def machine(call_id: str, request: Request, form: Form) -> None:
    center: CallCenter = request.app.state.calls
    if form.get("Machine", "").lower() != "true" or call_id not in center.live:
        return
    await center.end(call_id, Outcome.VOICEMAIL)


@router.post("/hangup/{call_id}", status_code=204)
async def hangup(call_id: str, request: Request, form: Form) -> None:
    center: CallCenter = request.app.state.calls
    if call_id not in center.live:
        return
    # Never answered: it rang out or was busy, so it is tried again within the sector's rules.
    outcome = None if _provider(center).was_answered(call_id) else Outcome.NO_ANSWER
    try:
        await center.end(call_id, outcome)
    except CallRefused:  # already recorded
        logger.debug("Status for a finished call: %s", call_id)


@router.post("/inbound")
async def inbound(request: Request, form: Form) -> Response:
    """A call to the business number: ring the owner first."""
    settings: Settings = request.app.state.settings
    owner = settings.owner_phone_number
    if not owner:
        return await _take_over(request, form)
    public = settings.public_base_url.rstrip("/")
    base = f"{public}/webhooks/plivo/inbound"
    return _xml(
        f'<Dial timeout="{settings.ring_seconds}" action={quoteattr(base + "/after")} '
        'method="POST" redirect="true" '
        # The key press stops the mobile operator's voicemail counting as an answer.
        f"confirmSound={quoteattr(base + '/confirm')} "
        'confirmKey="1" '
        f"callerId={quoteattr(form.get('To', ''))}>"
        f"<Number>{escape(owner)}</Number></Dial>"
    )


@router.api_route("/inbound/confirm", methods=["GET", "POST"])
async def confirm() -> Response:
    """Fixed words, played to the owner. It reads and changes nothing."""
    return _xml("<Speak>A customer is calling. Press 1 to accept.</Speak>")


@router.post("/inbound/after")
async def after(request: Request, form: Form) -> Response:
    if form.get("DialStatus") == "completed":  # the owner took the call
        return _xml(_HANG_UP)
    return await _take_over(request, form)


async def _take_over(request: Request, form: dict[str, str]) -> Response:
    center: CallCenter = request.app.state.calls
    settings: Settings = request.app.state.settings
    await request.app.state.data.load()
    call = await center.receive(form.get("From", ""), settings.inbound_sector)
    if not call:
        return _xml("<Speak>All our lines are busy. Our team will call you back.</Speak><Hangup/>")
    uuid = form.get("CallUUID", "")
    _provider(center).answered(call.id, uuid)
    request.app.state.incoming[uuid] = call.id
    return _stream(settings, call)


@router.post("/inbound/hangup", status_code=204)
async def inbound_hangup(request: Request, form: Form) -> None:
    center: CallCenter = request.app.state.calls
    call_id = request.app.state.incoming.pop(form.get("CallUUID", ""), None)
    if call_id and call_id in center.live:
        await center.end(call_id)
