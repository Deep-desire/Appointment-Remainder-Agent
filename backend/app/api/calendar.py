"""Connecting Google Calendar."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.api.deps import Data, get_data
from app.core.auth import Role, User, issue_state, read_state, require
from app.integrations.google_calendar import GoogleError
from app.schemas.api import CalendarSettings, ConnectCalendar, GoogleStatus, SignInLink

logger = logging.getLogger(__name__)
router = APIRouter(tags=["calendar"])
Store = Annotated[Data, Depends(get_data)]
Admin = Annotated[User, Depends(require(Role.ADMIN))]


@router.get(
    "/calendar/google",
    operation_id="getGoogleCalendar",
    dependencies=[Depends(require(Role.VIEWER))],
)
async def status(data: Store) -> GoogleStatus:
    state = await data.calendar.state()
    known = {k: v for k, v in (state or {}).items() if k in GoogleStatus.model_fields}
    return GoogleStatus(connected=bool(state), missing=data.calendar.missing, **known)


@router.put(
    "/calendar/google",
    operation_id="setGoogleCalendar",
    dependencies=[Depends(require(Role.ADMIN))],
)
async def settings(body: CalendarSettings, data: Store) -> GoogleStatus:
    await data.calendar.set_write_back(body.write_back)
    await data.calendar.send_changes()
    return await status(data)


@router.post("/calendar/google/connect", operation_id="connectGoogleCalendar")
async def connect(body: ConnectCalendar, request: Request, user: Admin, data: Store) -> SignInLink:
    data.sector(body.sector)
    state = issue_state({"sector": body.sector}, request.app.state.secret)
    return SignInLink(url=data.calendar.sign_in_url(state))


@router.get("/auth/google/callback", include_in_schema=False)
async def callback(
    request: Request, data: Store, code: str = "", state: str = "", error: str = ""
) -> RedirectResponse:
    """Google sends the browser here. The signed `state` shows that an admin started it."""
    claims = read_state(state, request.app.state.secret)
    result = "failed"
    if code and claims and not error:
        try:
            await data.calendar.connect(code, claims["sector"])
            result = "connected"
            await data.calendar.sync()
        except GoogleError as problem:
            # If connected, the status shows why the first check failed.
            logger.warning("Google Calendar: %s", problem)
    home = request.app.state.settings.frontend_url.rstrip("/")
    return RedirectResponse(f"{home}/#import?google={result}", status_code=303)


@router.post(
    "/calendar/google/sync",
    operation_id="syncGoogleCalendar",
    dependencies=[Depends(require(Role.STAFF))],
)
async def sync(data: Store) -> GoogleStatus:
    try:
        await data.calendar.sync()
    except GoogleError as problem:
        raise HTTPException(502, str(problem)) from None
    return await status(data)


@router.delete(
    "/calendar/google",
    operation_id="disconnectGoogleCalendar",
    status_code=204,
    dependencies=[Depends(require(Role.ADMIN))],
)
async def disconnect(data: Store) -> None:
    await data.calendar.disconnect()
