"""Routes only: they translate requests and call the domain."""

import asyncio
import hashlib
from datetime import UTC, datetime
from io import BytesIO
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from openpyxl import Workbook

from app.api.deps import Data, IdempotencyKey, get_data
from app.core.auth import Role, User, require
from app.domain.appointments import Actor, Appointment, Customer, staff_key
from app.domain.dashboard import count_upcoming, load_for_week
from app.domain.phones import normalise_phone
from app.schemas.api import (
    AppointmentEdit,
    AppointmentView,
    CancelRequest,
    Counts,
    Dashboard,
    FollowUpRequest,
    Load,
    NewAppointment,
    Reschedule,
)

router = APIRouter(tags=["appointments"])
CanRead = Depends(require(Role.VIEWER))
CanWrite = Depends(require(Role.STAFF))
Store = Annotated[Data, Depends(get_data)]


def _tell_calendar(background: BackgroundTasks, data: Store) -> None:
    """Runs after the reply, and only if the change succeeded."""
    background.add_task(data.calendar.send_changes)


Writes = [CanWrite, Depends(_tell_calendar)]
Staff = Annotated[User, Depends(require(Role.STAFF))]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell(value: object) -> str:
    text = str(value or "")
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def _phone(raw: str) -> str | None:
    if not raw.strip():
        return None
    number = normalise_phone(raw)
    if number is None:
        raise HTTPException(422, "Enter a phone number with 8 to 15 digits.")
    return number


def _local(value: datetime, request: Request) -> datetime:
    return value.replace(tzinfo=ZoneInfo(request.app.state.settings.default_timezone))


async def _existing(data: Data, appointment_id: str) -> Appointment:
    found = await data.store.get_appointment(appointment_id)
    if found is None:
        raise HTTPException(404, "There is no such booking.")
    return found


@router.get("/appointments", operation_id="listAppointments", dependencies=[CanRead])
async def list_appointments(sector: str, data: Store) -> list[AppointmentView]:
    data.sector(sector)
    items = await data.store.list_appointments(sector)
    # Together, because each view reads the database again.
    return list(await asyncio.gather(*map(data.view, items)))


@router.get("/appointments/export", operation_id="exportAppointments", dependencies=[CanRead])
async def export(sector: str, data: Store) -> Response:
    data.sector(sector)
    book = Workbook()
    sheet = book.active
    assert sheet is not None  # noqa: S101
    sheet.append(["Name", "Phone", "Email", "Service", "Staff", "Start", "Minutes", "Status"])
    for item in await data.store.list_appointments(sector):
        view = await data.view(item)
        start = item.start_utc.astimezone(item.zone).strftime("%Y-%m-%d %H:%M")
        sheet.append(
            [
                _cell(view.name),
                view.phone or "",
                _cell(view.email),
                _cell(view.service),
                _cell(view.staff),
                start,
                view.minutes,
                view.status,
            ]
        )
    content = BytesIO()
    book.save(content)
    headers = {"Content-Disposition": f'attachment; filename="{sector}-bookings.xlsx"'}
    return Response(content.getvalue(), media_type=XLSX, headers=headers)


@router.get("/slots", operation_id="freeSlots", dependencies=[CanRead])
async def slots(appointment_id: str, data: Store) -> list[datetime]:
    await _existing(data, appointment_id)
    return (await data.bookings.free_times(appointment_id))[:40]


@router.post(
    "/appointments/{appointment_id}/reschedule",
    operation_id="rescheduleAppointment",
    dependencies=Writes,
)
async def reschedule(
    appointment_id: str,
    body: Reschedule,
    request: Request,
    key: IdempotencyKey,
    data: Store,
    user: Staff,
) -> AppointmentView:
    await _existing(data, appointment_id)
    moved = await data.bookings.reschedule(
        appointment_id, _local(body.start, request), actor=Actor.STAFF, key=key
    )
    await data.record(user.email, "Booking moved", appointment_id)
    return await data.view(moved)


@router.get("/dashboard", operation_id="getDashboard", dependencies=[CanRead])
async def dashboard(sector: str, data: Store) -> Dashboard:
    data.sector(sector)
    now = datetime.now(UTC)
    items = await data.store.list_appointments(sector)
    views = await asyncio.gather(*map(data.view, items))
    needs = [v for v in views if v.team_reason]
    calls = sorted(
        (v for v in views if v.next_call_at_utc and v.start_utc > now),
        key=lambda v: v.next_call_at_utc or now,
    )
    return Dashboard(
        counts=Counts(**count_upcoming(items, now), needs_team=len(needs)),
        needs_team=needs,
        next_calls=calls[:8],
        upcoming=[v for v in views if v.start_utc > now][:8],
        staff_load=[Load(**vars(x)) for x in load_for_week(items, now, by_staff=True)],
        service_load=[Load(**vars(x)) for x in load_for_week(items, now, by_staff=False)],
    )


@router.post(
    "/appointments", operation_id="createAppointment", status_code=201, dependencies=Writes
)
async def create(
    body: NewAppointment, request: Request, key: IdempotencyKey, data: Store, user: Staff
) -> AppointmentView:
    data.sector(body.sector)
    settings = request.app.state.settings
    ident = "apt_" + hashlib.sha256(key.encode()).hexdigest()[:20]
    customer = Customer(
        id=ident.replace("apt_", "cus_"),
        tenant_id=settings.tenant_id,
        name=body.name,
        phone=_phone(body.phone),
        email=body.email.lower() or None,
    )
    item = Appointment(
        id=ident,
        tenant_id=settings.tenant_id,
        sector=body.sector,
        customer_id=customer.id,
        staff_id=staff_key(body.staff),
        staff_name=body.staff or None,
        service=body.service,
        start_utc=_local(body.start, request),
        time_zone=settings.default_timezone,
        minutes=body.minutes,
    )
    new = await data.store.get_appointment(ident) is None
    if new:
        await data.store.save_customer(customer)
    try:
        saved = await data.bookings.create(item, actor=Actor.STAFF, key=key)
    except Exception:
        if new:
            await data.store.delete_customer(customer.id)
        raise
    if new:
        await data.record(user.email, "Booking added", ident)
    return await data.view(saved)


@router.patch("/appointments/{appointment_id}", operation_id="editAppointment", dependencies=Writes)
async def edit(
    appointment_id: str,
    body: AppointmentEdit,
    request: Request,
    key: IdempotencyKey,
    data: Store,
    user: Staff,
) -> AppointmentView:
    current = await _existing(data, appointment_id)
    customer = await data.store.get_customer(current.customer_id)
    if customer is None:
        raise HTTPException(500, "A booking has lost its customer record.")
    changes: dict[str, object] = {}
    if body.name is not None:
        changes["name"] = body.name
    if body.email is not None:
        changes["email"] = body.email.lower() or None
    if body.phone is not None:
        number = _phone(body.phone)
        if number != customer.phone:
            changes.update(phone=number, phone_is_wrong=False)

    # The booking first: if the new time is refused, the customer record stays as it was.
    saved = await data.bookings.edit(
        appointment_id,
        actor=Actor.STAFF,
        key=key,
        service=body.service,
        staff=body.staff,
        minutes=body.minutes,
        start=_local(body.start, request) if body.start else None,
    )
    if changes:
        await data.store.save_customer(customer.model_copy(update=changes))
        saved = await data.bookings.replan(appointment_id)
    await data.record(user.email, "Booking edited", appointment_id)
    return await data.view(saved)


@router.post(
    "/appointments/{appointment_id}/confirm",
    operation_id="confirmAppointment",
    dependencies=Writes,
)
async def confirm(
    appointment_id: str, key: IdempotencyKey, data: Store, user: Staff
) -> AppointmentView:
    await _existing(data, appointment_id)
    done = await data.bookings.confirm(appointment_id, actor=Actor.STAFF, key=key)
    await data.record(user.email, "Booking confirmed", appointment_id)
    return await data.view(done)


@router.post(
    "/appointments/{appointment_id}/cancel",
    operation_id="cancelAppointment",
    dependencies=Writes,
)
async def cancel(
    appointment_id: str, body: CancelRequest, key: IdempotencyKey, data: Store, user: Staff
) -> AppointmentView:
    await _existing(data, appointment_id)
    done = await data.bookings.cancel(
        appointment_id, actor=Actor.STAFF, key=key, reason=body.reason or None
    )
    await data.record(user.email, "Booking cancelled", appointment_id)
    return await data.view(done)


@router.post(
    "/appointments/{appointment_id}/follow-up",
    operation_id="closeFollowUp",
    dependencies=Writes,
)
async def follow_up(
    appointment_id: str, body: FollowUpRequest, key: IdempotencyKey, data: Store, user: Staff
) -> AppointmentView:
    await _existing(data, appointment_id)
    done = await data.bookings.close_follow_up(appointment_id, body.resolution, key=key)
    await data.record(user.email, f"Followed up: {body.resolution}", appointment_id)
    return await data.view(done)
