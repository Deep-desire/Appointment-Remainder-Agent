"""File import: a preview that saves nothing, then the import of the chosen rows."""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from app.api.deps import Data, get_data
from app.core.auth import Role, User, require
from app.domain.appointments import Actor, Appointment, Customer, Source, staff_key
from app.domain.booking import BookingError
from app.domain.phones import normalise_phone
from app.domain.sectors import SectorConfig
from app.domain.slots import MAX_MINUTES
from app.domain.storage import Conflict, SlotTaken
from app.integrations.file_import import RawRow, read_rows
from app.integrations.file_text import MAX_FILE_BYTES, UnreadableFile
from app.schemas.api import ImportRequest, ImportResult, ImportRow

router = APIRouter(tags=["imports"])
Store = Annotated[Data, Depends(get_data)]
Staff = Annotated[User, Depends(require(Role.STAFF))]

_PHONE = re.compile(r"\+?\d[\d ()-]{8,16}\d")
SOURCES = {".csv": Source.CSV, ".xlsx": Source.EXCEL, ".ics": Source.ICS}


def _ident(sector: str, uid: str) -> str:
    return "apt_i_" + hashlib.sha256(f"{sector}|{uid}".encode()).hexdigest()[:20]


def _title(raw: RawRow, config: SectorConfig) -> tuple[str, str]:
    """A calendar title such as "Teeth cleaning - Kiran" into service and name."""
    title = raw.service
    known = next((s.name for s in config.services if s.name.casefold() in title.casefold()), "")
    parts = [p for p in re.split(r"\s+(?:-|\u2013|with|for)\s+|:\s+", title) if p]
    rest = [p for p in parts if not (known and known.casefold() in p.casefold())]
    return known or title, (rest[0] if known and rest else title)


async def _judge(data: Data, config: SectorConfig, raw: RawRow, row: ImportRow) -> ImportRow:
    """Fill in what can be found, and list what is wrong."""
    flags: list[str] = []
    if not row.phone and row.email:
        for known in await data.store.list_customers():
            if known.email == row.email.lower() and known.phone:
                row.phone = known.phone
                break
    existing = await data.store.get_appointment(_ident(config.sector, row.uid))
    if not row.name:
        flags.append("Name missing")
    if row.start is None:
        flags.append("Date cannot be read")
    elif row.start <= datetime.now(ZoneInfo(row.time_zone)).replace(tzinfo=None):
        flags.append("In the past")
    if existing and row.start:
        same = existing.start_utc == row.start.replace(tzinfo=ZoneInfo(row.time_zone))
        flags.append("Already imported" if same else "Time changed")
    elif row.start and row.name:
        at = row.start.replace(tzinfo=ZoneInfo(row.time_zone))
        for item in await data.store.list_appointments(config.sector):
            if item.start_utc == at:
                person = await data.store.get_customer(item.customer_id)
                if person and person.name.casefold() == row.name.casefold():
                    flags.append("Already booked")
                    break
    if raw.repeats:
        flags.append("Repeats: only the first is imported")
    if not row.phone:
        flags.append("Phone missing")
    blocking = {"Name missing", "Date cannot be read", "In the past", "Already imported"}
    row.can_import = not (blocking | {"Already booked"}) & set(flags)
    row.flags = flags
    return row


@router.post("/imports/preview", operation_id="previewImport")
async def preview(
    request: Request,
    sector: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    user: Staff,
    data: Store,
) -> list[ImportRow]:
    config = data.sector(sector)
    zone = request.app.state.settings.default_timezone
    name = file.filename or ""
    try:
        raws = read_rows(name, await file.read(MAX_FILE_BYTES + 1), ZoneInfo(zone))
    except UnreadableFile as error:
        raise HTTPException(422, str(error)) from None
    source = SOURCES[PurePath(name).suffix.lower()]
    rows = []
    for raw in raws:
        service, person, phone = raw.service, raw.name, raw.phone
        if source is Source.ICS:
            service, person = _title(raw, config)
            found = _PHONE.search(phone)
            phone = found[0] if found else ""
        default = next((s for s in config.services if s.name == service), None)
        row = ImportRow(
            uid=raw.uid[:200],
            source=source,
            name=person[:120],
            phone=normalise_phone(phone) or "",
            email=raw.email[:200],
            service=(service or config.services[0].name)[:120],
            staff=raw.staff[:120],
            start=raw.start,
            time_zone=zone,
            minutes=min(raw.minutes or (default.minutes if default else 30), MAX_MINUTES),
        )
        rows.append(await _judge(data, config, raw, row))
    return rows


@router.post("/imports", operation_id="commitImport")
async def commit(body: ImportRequest, request: Request, user: Staff, data: Store) -> ImportResult:
    """Every row is judged again here: the preview is only advice."""
    config = data.sector(body.sector)
    settings = request.app.state.settings
    result = ImportResult(added=0, updated=0, skipped=0)
    for row in body.rows:
        row.time_zone = settings.default_timezone
        row.phone = normalise_phone(row.phone) or ""
        row = await _judge(data, config, RawRow(uid=row.uid), row)
        if not row.can_import or row.start is None:
            result.skipped += 1
            continue
        ident = _ident(config.sector, row.uid)
        start = row.start.replace(tzinfo=ZoneInfo(row.time_zone))
        try:
            if await data.store.get_appointment(ident):
                await data.bookings.edit(
                    ident,
                    actor=Actor.STAFF,
                    key=f"import:{start.isoformat()}",
                    start=start,
                    minutes=row.minutes,
                )
                result.updated += 1
                continue
            customer = Customer(
                id=ident.replace("apt_", "cus_"),
                tenant_id=settings.tenant_id,
                name=row.name,
                phone=row.phone or None,
                email=row.email.lower() or None,
            )
            await data.store.save_customer(customer)
            item = Appointment(
                id=ident,
                tenant_id=settings.tenant_id,
                sector=config.sector,
                customer_id=customer.id,
                staff_id=staff_key(row.staff),
                staff_name=row.staff or None,
                service=row.service,
                start_utc=start.astimezone(UTC),
                time_zone=row.time_zone,
                minutes=row.minutes,
                source=row.source,
            )
            try:
                await data.bookings.create(item, actor=Actor.STAFF, key=f"import:{ident}")
            except Exception:
                await data.store.delete_customer(customer.id)
                raise
            result.added += 1
        except (BookingError, SlotTaken, Conflict):
            result.skipped += 1
    await data.record(
        user.email, f"Imported {result.added} new, {result.updated} changed", body.sector
    )
    return result
