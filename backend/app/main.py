"""API entry point: uvicorn app.main:create_app --factory"""

import asyncio
import logging
import secrets
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from azure.core.exceptions import AzureError
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import appointments, auth, calendar, health, sample_data, sectors
from app.api.deps import add_error_handlers, build_data
from app.core.config import AppEnv, ConfigError, Settings, get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    store = app.state.data.store
    try:
        try:
            await store.check()
        except AzureError as error:
            # The SDK's own message can be long and name the account; its type is enough.
            raise RuntimeError(
                f"Cannot reach Cosmos DB ({type(error).__name__}). Check COSMOS_ENDPOINT, "
                "COSMOS_KEY, COSMOS_DATABASE, the containers and your network."
            ) from None
        checking = asyncio.create_task(app.state.data.calendar.run())
        try:
            yield
        finally:
            checking.cancel()
    finally:
        await store.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        try:
            settings = get_settings()
        except ConfigError as error:
            sys.exit(str(error))
        configure_logging(settings.secret_values())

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
    add_error_handlers(app)
    for module in (health, auth, sectors, appointments, sample_data, calendar):
        app.include_router(module.router)
    logger.info(
        "API started: env=%s mock=%s storage=%s",
        settings.app_env,
        settings.mock_mode,
        "cosmos" if settings.uses_cosmos else "memory",
    )
    return app
