"""Settings from environment variables, validated at startup.

Error messages name variables and never contain their values.
"""

import re
from enum import StrEnum
from functools import lru_cache
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Needed only when MOCK_MODE=false. APP_ENV is always needed.
REQUIRED_FOR_REAL_SERVICES = (
    "PUBLIC_BASE_URL",
    "FRONTEND_URL",
    "APP_SECRET",
    "TENANT_ID",
    "DEEPGRAM_API_KEY",
    "CARTESIA_API_KEY",
    "CARTESIA_VOICE_ID_HI",
    "CARTESIA_VOICE_ID_EN",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_DEPLOYMENT",
    "AZURE_OPENAI_API_VERSION",
    "COSMOS_ENDPOINT",
    "COSMOS_KEY",
    "COSMOS_DATABASE",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_PHONE_NUMBER",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REDIRECT_URI",
    "ENTRA_TENANT_ID",
    "ENTRA_CLIENT_ID",
    "SERVICEBUS_CONNECTION_STRING",
)

MIN_APP_SECRET_LENGTH = 32
_E164 = re.compile(r"\+[1-9]\d{7,14}")


class ConfigError(RuntimeError):
    """The environment is incomplete or unsafe. The process must not start."""


class AppEnv(StrEnum):
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
        frozen=True,
    )

    # No default: an unset APP_ENV must never be mistaken for a safe one.
    app_env: AppEnv
    mock_mode: bool = False
    # Where data is kept in mock mode. Real services always use Cosmos DB.
    storage: Literal["memory", "cosmos"] = "memory"
    public_base_url: str = "http://localhost:8000"
    frontend_url: str = "http://localhost:5173"
    app_secret: SecretStr | None = None
    allowed_test_numbers: str = ""

    tenant_id: str = "client1"
    default_timezone: str = "Asia/Kolkata"

    deepgram_api_key: SecretStr | None = None
    cartesia_api_key: SecretStr | None = None
    cartesia_voice_id_hi: str | None = None
    cartesia_voice_id_en: str | None = None
    azure_openai_api_key: SecretStr | None = None
    azure_openai_endpoint: str | None = None
    azure_openai_deployment: str | None = None
    azure_openai_api_version: str | None = None
    cosmos_endpoint: str | None = None
    cosmos_key: SecretStr | None = None
    cosmos_database: str | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_phone_number: str | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    entra_tenant_id: str | None = None
    entra_client_id: str | None = None
    servicebus_connection_string: SecretStr | None = None

    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    applicationinsights_connection_string: SecretStr | None = None

    plivo_auth_id: str | None = None
    plivo_auth_token: SecretStr | None = None
    plivo_phone_number: str | None = None

    @field_validator("app_env", mode="before")
    @classmethod
    def _lower_case_env(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def uses_cosmos(self) -> bool:
        return self.storage == "cosmos" or not self.mock_mode

    @property
    def test_numbers(self) -> frozenset[str]:
        return frozenset(n.strip() for n in self.allowed_test_numbers.split(",") if n.strip())

    @property
    def dev_login_enabled(self) -> bool:
        return self.mock_mode and self.app_env is not AppEnv.PRODUCTION

    def secret_values(self) -> list[str]:
        """Every configured secret, so that logging can blank them out."""
        return [value.get_secret_value() for _, value in self if isinstance(value, SecretStr)]


def _problems(settings: Settings) -> list[str]:
    problems: list[str] = []
    if settings.app_env is AppEnv.PRODUCTION and settings.mock_mode:
        problems.append(
            "MOCK_MODE must be false when APP_ENV=production "
            "(mock mode enables the development login)."
        )

    if settings.mock_mode and settings.storage == "cosmos":
        unset = [
            name
            for name in ("COSMOS_ENDPOINT", "COSMOS_KEY", "COSMOS_DATABASE")
            if not getattr(settings, name.lower())
        ]
        if unset:
            problems.append("Missing variables (STORAGE=cosmos): " + ", ".join(unset))

    if not settings.mock_mode:
        missing = [
            name
            for name in REQUIRED_FOR_REAL_SERVICES
            # A default does not count: the variable has to be set.
            if name.lower() not in settings.model_fields_set
        ]
        if missing:
            problems.append("Missing variables (MOCK_MODE=false): " + ", ".join(missing))
        secret = settings.app_secret
        if secret and len(secret.get_secret_value()) < MIN_APP_SECRET_LENGTH:
            problems.append(f"APP_SECRET must be at least {MIN_APP_SECRET_LENGTH} characters.")
        if "public_base_url" in settings.model_fields_set and not (
            settings.public_base_url.startswith("https://")
        ):
            problems.append("PUBLIC_BASE_URL must start with https:// when MOCK_MODE=false.")

    if any(not _E164.fullmatch(n) for n in settings.test_numbers):
        problems.append(
            "ALLOWED_TEST_NUMBERS must be a comma-separated list like +<country><number>."
        )

    try:
        ZoneInfo(settings.default_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        problems.append("DEFAULT_TIMEZONE is not a known time zone.")
    return problems


def load_settings(**overrides: Any) -> Settings:
    """Read and check the environment, or raise ConfigError listing what is wrong."""
    try:
        settings = Settings(**overrides)
    except ValidationError as error:
        lines = [
            f"{'.'.join(str(part) for part in item['loc']).upper()}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)
        ]
        # "from None" keeps pydantic's own traceback, and any values, out of the output.
        raise ConfigError("Invalid configuration:\n  " + "\n  ".join(lines)) from None

    problems = _problems(settings)
    if problems:
        raise ConfigError("Invalid configuration:\n  " + "\n  ".join(problems))
    return settings


@lru_cache
def get_settings() -> Settings:
    return load_settings()
