"""Made-up bookings for trying the app. Mock mode only."""

from datetime import datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request

from app.api.deps import Data, get_data
from app.core.auth import Role, require
from app.domain.appointments import Actor, Appointment, Customer, staff_key
from app.domain.outcomes import CallResult, Outcome
from app.domain.sectors import DAY_NUMBER, SectorConfig
from app.domain.storage import SlotTaken

router = APIRouter(tags=["sample data"], dependencies=[Depends(require(Role.STAFF))])
_NAMES = ("Asha", "Bharat", "Chitra", "Dev", "Esha")


def _start(config: SectorConfig, index: int, zone: ZoneInfo) -> datetime:
    """The index-th coming open day (tomorrow is the first), later in the day each time."""
    open_days = {DAY_NUMBER[d] for d in config.open_days}
    day = datetime.now(zone).date()
    left = index // 2 + 1
    while left:
        day += timedelta(days=1)
        left -= day.weekday() in open_days
    hour = config.booking_hours[0] + 1 + (index % 2) * 3
    return datetime.combine(day, time(hour), zone)


async def _load_sector(data: Data, config: SectorConfig, tenant: str, zone_name: str) -> None:
    zone = ZoneInfo(zone_name)
    for index, name in enumerate(_NAMES):
        ident = f"apt_sample_{config.sector}_{index}"
        if await data.store.get_appointment(ident):
            continue
        number = list(data.sectors).index(config.sector) * 10 + index
        customer = Customer(
            id=f"cus_sample_{config.sector}_{index}",
            tenant_id=tenant,
            name=f"{name} Sample",
            phone=None if index == 3 else f"+9190000{number:05d}",
        )
        staff = f"{config.staff_label} {'AB'[index % 2]} (sample)"
        service = config.services[index % len(config.services)]
        item = Appointment(
            id=ident,
            tenant_id=tenant,
            sector=config.sector,
            customer_id=customer.id,
            staff_id=staff_key(staff),
            staff_name=staff,
            service=service.name,
            start_utc=_start(config, index, zone),
            time_zone=zone_name,
            minutes=service.minutes,
        )
        await data.store.save_customer(customer)
        try:
            await data.bookings.create(item, actor=Actor.STAFF, key=ident)
        except SlotTaken:
            continue  # a real booking is already there
        if index == 0:
            await data.bookings.confirm(ident, actor=Actor.STAFF, key=ident)
        if index in (1, 2):
            outcome = Outcome.CALLBACK_NEEDED if index == 1 else Outcome.NO_ANSWER
            await data.bookings.record_call(ident, CallResult(outcome=outcome), key=ident)


@router.post("/sample-data", operation_id="loadSampleData", status_code=204)
async def load_sample_data(request: Request, data: Annotated[Data, Depends(get_data)]) -> None:
    settings = request.app.state.settings
    for config in data.sectors.values():
        await _load_sector(data, config, settings.tenant_id, settings.default_timezone)
