"""API entry point: uvicorn app.main:create_app --factory"""

import asyncio
import logging
import secrets
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from azure.core.exceptions import AzureError
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.intent import RulesUnderstanding
from app.api import (
    agent_tools,
    agents,
    appointments,
    auth,
    calendar,
    calls,
    content,
    health,
    imports,
    phone,
    sample_data,
    sectors,
)
from app.api.deps import add_error_handlers, build_data
from app.core.config import AppEnv, ConfigError, Settings, get_settings
from app.core.logging import configure_logging
from app.domain.phones import normalise_phone
from app.telephony.base import SimulatedTelephony
from app.workers.dispatcher import CallCenter, CallRefused

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    store = app.state.data.store
    try:
        try:
            await store.check()
            await app.state.data.load()
        except AzureError as error:
            # The SDK's own message can be long and name the account; its type is enough.
            raise RuntimeError(
                f"Cannot reach Cosmos DB ({type(error).__name__}). Check COSMOS_ENDPOINT, "
                "COSMOS_KEY, COSMOS_DATABASE, the containers and your network."
            ) from None
        checking = asyncio.create_task(app.state.data.calendar.run())
        calling = asyncio.create_task(app.state.calls.run())
        try:
            yield
        finally:
            checking.cancel()
            calling.cancel()
    finally:
        await store.close()


def connect_voice(app: FastAPI, settings: Settings) -> None:
    """Swap the pretend telephone for Twilio or Plivo (imported here: the libraries are large)."""
    from app.agent.model import azure_assist
    from app.api import media

    calls = app.state.calls
    public = settings.public_base_url
    if settings.phone_provider == "plivo":
        from app.api import plivo_webhooks as webhooks
        from app.telephony.plivo import PlivoTelephony, plivo_client

        number = normalise_phone(settings.plivo_phone_number) or ""
        calls.telephony = PlivoTelephony(plivo_client(settings), number, public)
    else:
        from app.api import webhooks  # type: ignore[no-redef]
        from app.telephony.twilio import TwilioTelephony, twilio_client

        number = settings.twilio_phone_number or ""
        calls.telephony = TwilioTelephony(twilio_client(settings), number, public)
    from app.agent import voice_agent

    calls.custom_agents = voice_agent.own_model(settings) is not None
    key = settings.azure_openai_api_key
    if key and settings.azure_openai_endpoint and settings.azure_openai_deployment:
        calls.use_assist(
            azure_assist(
                settings.azure_openai_endpoint,
                settings.azure_openai_deployment,
                settings.azure_openai_api_version or "2024-10-21",
                key.get_secret_value(),
            )
        )
    app.include_router(webhooks.router)
    app.include_router(media.router)


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        try:
            settings = get_settings()
        except ConfigError as error:
            sys.exit(str(error))
        configure_logging(
            settings.secret_values(), readable=settings.app_env is not AppEnv.PRODUCTION
        )

    production = settings.app_env is AppEnv.PRODUCTION
    app = FastAPI(
        title="Appointment Reminder Agent",
        version="0.1.0",
        lifespan=_lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_url.rstrip("/")],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    secret = settings.app_secret
    # Without APP_SECRET (mock mode only), sessions end when the server restarts.
    app.state.secret = secret.get_secret_value().encode() if secret else secrets.token_bytes(32)
    app.state.data = build_data(settings)
    app.state.entra = None
    if not settings.dev_login_enabled:
        from app.core.entra import EntraVerifier

        app.state.entra = EntraVerifier(
            settings.entra_tenant_id or "", settings.entra_client_id or ""
        )
    data = app.state.data
    app.state.plivo_account = None  # made on first use
    app.state.incoming = {}  # Plivo CallUUID -> our call ID
    app.state.calls = CallCenter(
        data=data,
        telephony=SimulatedTelephony(),
        understanding=RulesUnderstanding(),
        production=production,
        allowed_numbers=settings.test_numbers,
        tenant_id=settings.tenant_id,
        clock=lambda: datetime.now(UTC),
        after_call=data.calendar.send_changes,
        zone=settings.default_timezone,
    )
    if settings.uses_real_voice:
        connect_voice(app, settings)
    add_error_handlers(app)

    async def refused(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    app.add_exception_handler(CallRefused, refused)
    for module in (
        health,
        auth,
        sectors,
        appointments,
        sample_data,
        calendar,
        content,
        calls,
        imports,
        agent_tools,
        agents,
        phone,
    ):
        app.include_router(module.router)
    logger.info(
        "API started: env=%s mock=%s storage=%s",
        settings.app_env,
        settings.mock_mode,
        "cosmos" if settings.uses_cosmos else "memory",
    )
    return app
