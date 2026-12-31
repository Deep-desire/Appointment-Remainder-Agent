"""Call desk and call history."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import Data, get_data
from app.core.auth import Role, User, require
from app.domain.outcomes import CallRecord, Outcome
from app.schemas.api import CallDesk, LiveCallView, NewCall, Spoken
from app.workers.dispatcher import CallCenter, LiveCall

router = APIRouter(tags=["calls"])
Store = Annotated[Data, Depends(get_data)]
Viewer = Depends(require(Role.VIEWER))
Staff = Annotated[User, Depends(require(Role.STAFF))]


def _center(request: Request, data: Store) -> CallCenter:
    center: CallCenter = request.app.state.calls
    return center


Center = Annotated[CallCenter, Depends(_center)]


def _view(call: LiveCall) -> LiveCallView:
    conversation = call.conversation
    return LiveCallView(
        id=call.id,
        appointment_id=call.appointment.id,
        sector=call.appointment.sector,
        name=conversation.customer.name,
        service=call.appointment.service,
        started_at=call.started_at,
        stage=conversation.stage,
        ended=conversation.ended,
        transcript=conversation.transcript,
    )


@router.get("/calls/desk", operation_id="getCallDesk", dependencies=[Viewer])
async def desk(center: Center, data: Store) -> CallDesk:
    business = await data.business()
    queued = []
    for ident in center.queue[:50]:
        item = await data.store.get_appointment(ident)
        if item:
            queued.append(await data.view(item))
    return CallDesk(
        live=[_view(c) for c in center.live.values()],
        queue=queued,
        auto_calling=business.auto_calling,
        simulated=not center.telephony.real,
    )


@router.post("/calls", operation_id="startCall", status_code=201)
async def start(body: NewCall, user: Staff, center: Center, data: Store) -> LiveCallView:
    call = await center.dial(body.appointment_id)
    await data.record(user.email, "Call started", body.appointment_id)
    return _view(call)


@router.post("/calls/queue/stop", operation_id="stopQueue")
async def stop_queue(user: Staff, center: Center, data: Store) -> CallDesk:
    current = (await data.business()).model_copy(update={"auto_calling": False})
    await data.store.save_document("business", current.model_dump(mode="json"))
    center.stop_queue()
    await data.record(user.email, "Automatic calling stopped")
    return await desk(center, data)


@router.post("/calls/{call_id}/say", operation_id="sayInCall")
async def say(call_id: str, body: Spoken, user: Staff, center: Center) -> LiveCallView:
    """Simulated calls only: the typed words stand for the customer's voice."""
    if center.telephony.real:
        raise HTTPException(409, "This is a real call: the customer speaks for themselves.")
    call, _ = await center.say(call_id, body.text)
    return _view(call)


@router.post("/calls/{call_id}/end", operation_id="endCall", status_code=204)
async def end(
    call_id: str,
    user: Staff,
    center: Center,
    data: Store,
    outcome: Outcome | None = None,
) -> None:
    if outcome not in (None, Outcome.NO_ANSWER, Outcome.VOICEMAIL):
        raise HTTPException(422, "Only no answer or voicemail can be chosen.")
    await center.end(call_id, outcome)
    await data.record(user.email, "Call ended", call_id)


@router.get("/calls", operation_id="listCalls", dependencies=[Viewer])
async def history(data: Store, sector: str | None = None) -> list[CallRecord]:
    records = [CallRecord(**c) for c in await data.store.list_items("calls")]
    if sector:
        records = [r for r in records if r.sector == sector]
    return sorted(records, key=lambda r: r.started_at, reverse=True)[:200]
