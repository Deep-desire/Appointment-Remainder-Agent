"""Phone numbers in Settings. The provider's keys stay in .env and are never sent to the page."""

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from plivo.exceptions import PlivoRestError

from app.api.deps import Data, get_data
from app.core.auth import Role, User, require
from app.core.config import AppEnv, Settings
from app.domain.phone import SAME_AS_AGENTS_PAGE, STANDARD_SCRIPT, PhoneSettings
from app.domain.phones import normalise_phone
from app.integrations import plivo_account
from app.schemas.api import AccountNumberView, ConnectNumber, PhoneView

logger = logging.getLogger(__name__)
router = APIRouter(tags=["phone"])
Store = Annotated[Data, Depends(get_data)]
Viewer = Depends(require(Role.VIEWER))
Admin = Annotated[User, Depends(require(Role.ADMIN))]


def _account_ready(settings: Settings) -> bool:
    if settings.phone_provider == "plivo":
        return bool(settings.plivo_auth_id and settings.plivo_auth_token)
    return bool(settings.twilio_account_sid and settings.twilio_auth_token)


def _public_ok(settings: Settings) -> bool:
    return settings.public_base_url.startswith("https://") and settings.is_reached_from_outside


def _view(settings: Settings, saved: PhoneSettings) -> PhoneView:
    plivo = settings.phone_provider == "plivo"
    account = (settings.plivo_auth_id if plivo else settings.twilio_account_sid) or ""
    env_number = settings.plivo_phone_number if plivo else settings.twilio_phone_number
    return PhoneView(
        settings=saved,
        provider=settings.phone_provider,
        account_ready=_account_ready(settings),
        account_id=f"…{account[-4:]}" if account else "",
        public_url=settings.public_base_url,
        public_ok=_public_ok(settings),
        real_calls=settings.uses_real_voice,
        env_number=normalise_phone(env_number) or "",
        env_forward_to=settings.owner_phone_number or "",
        env_sector=settings.inbound_sector,
    )


@router.get("/phone", operation_id="getPhone", dependencies=[Viewer])
async def get_phone(request: Request, data: Store) -> PhoneView:
    return _view(request.app.state.settings, await data.phone())


@router.put("/phone", operation_id="savePhone")
async def save_phone(body: PhoneSettings, request: Request, user: Admin, data: Store) -> PhoneView:
    settings: Settings = request.app.state.settings
    book = await data.agents()
    for line in body.numbers:
        if line.sector not in data.sectors:
            raise HTTPException(422, "There is no such sector.")
        if line.agent not in (SAME_AS_AGENTS_PAGE, STANDARD_SCRIPT) and not book.find(line.agent):
            raise HTTPException(422, "There is no such agent.")
        # The same rule as for every other real call outside production.
        if (
            line.forward_to
            and settings.app_env is not AppEnv.PRODUCTION
            and line.forward_to not in settings.test_numbers
        ):
            raise HTTPException(
                422,
                f"{line.forward_to} is not in ALLOWED_TEST_NUMBERS, so it cannot be rung "
                "outside production.",
            )
    await data.store.save_document("phone", body.model_dump(mode="json"))
    await data.record(user.email, "Phone numbers changed")
    return _view(settings, body)


def _client(request: Request) -> Any:
    settings: Settings = request.app.state.settings
    if settings.phone_provider != "plivo" or not _account_ready(settings):
        raise HTTPException(409, "Set PHONE_PROVIDER=plivo, PLIVO_AUTH_ID and PLIVO_AUTH_TOKEN.")
    if request.app.state.plivo_account is None:
        from app.telephony.plivo import plivo_client  # the library is large

        request.app.state.plivo_account = plivo_client(settings)
    return request.app.state.plivo_account


async def _ask_plivo(function: Any, *args: Any) -> Any:
    try:
        return await asyncio.to_thread(function, *args)
    except (PlivoRestError, OSError) as error:
        # Plivo's message can repeat the number; the type is enough.
        logger.warning("Plivo refused: %s", type(error).__name__)
        raise HTTPException(
            502, f"Plivo did not accept the request ({type(error).__name__})."
        ) from None


@router.get("/phone/account", operation_id="phoneAccount")
async def account(request: Request, user: Admin) -> list[AccountNumberView]:
    """The numbers in the Plivo account, and where their calls go now."""
    found = await _ask_plivo(plivo_account.numbers, _client(request))
    ours = plivo_account.inbound_url(request.app.state.settings.public_base_url)
    return [AccountNumberView(**n._asdict(), connected=n.answer_url == ours) for n in found]


@router.post("/phone/connect", operation_id="connectNumber")
async def connect(
    body: ConnectNumber, request: Request, user: Admin, data: Store
) -> list[AccountNumberView]:
    settings: Settings = request.app.state.settings
    client = _client(request)
    if not (await data.phone()).find(body.number):
        raise HTTPException(409, "Add the number and save before connecting it.")
    if not settings.uses_real_voice:
        # Nothing here would answer: the provider's addresses exist only for real calls.
        raise HTTPException(409, "Set VOICE=real and restart before connecting a number.")
    if not _public_ok(settings):
        raise HTTPException(409, "PUBLIC_BASE_URL must be your public https address.")
    await _ask_plivo(plivo_account.connect, client, body.number, settings.public_base_url)
    await data.record(user.email, f"Number connected for incoming calls: {body.number}")
    return await account(request, user)
