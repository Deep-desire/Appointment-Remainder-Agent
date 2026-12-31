"""JSON-lines logging that blanks phone numbers and configured secrets.

This is a safety net. Code must still not pass personal data or secrets to the logger.
"""

import json
import logging
import re
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from loguru import Message

_PHONE = re.compile(
    r"(?:\+|%2[Bb])\d(?:[ -]?\d){7,14}"  # international, plain or URL-encoded
    r"|(?<![A-Za-z0-9.-])\d{10,15}(?![\w-])"  # local number with no prefix
)

# One-time sign-in values that arrive in a web address.
_ONE_TIME = re.compile(r"([?&](?:code|state)=)[^&\s\"]+")


# The single-use token in a Plivo audio stream's address.
_STREAM_TOKEN = re.compile(r"(/media/plivo/[^/\s\"]+/)[^/\s\"?]+")


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[secret]")
    text = _STREAM_TOKEN.sub(r"\1[hidden]", _ONE_TIME.sub(r"\1[hidden]", text))
    return _PHONE.sub("[phone]", text)


class RedactingJsonFormatter(logging.Formatter):
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        # Longest first, so a secret that contains another is removed whole.
        self._secrets = sorted(secrets, key=len, reverse=True)

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + self.formatException(record.exc_info)
        return json.dumps(
            {
                "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": redact(message, self._secrets),
            },
            ensure_ascii=False,
        )


def configure_logging(secrets: Iterable[str] = (), level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingJsonFormatter(secrets))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # These log every request with its address, which can hold a phone number.
    for name in ("azure", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    # Uvicorn installs its own handlers; route its records through ours instead.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    _capture_voice_library_logs()


def _capture_voice_library_logs() -> None:
    """Pipecat logs through loguru, and at DEBUG it prints what callers said."""
    from loguru import logger

    def forward(message: "Message") -> None:
        record = message.record
        logging.getLogger("pipecat").log(record["level"].no, "%s", record["message"])

    logger.remove()
    logger.add(forward, level="WARNING", format="{message}", backtrace=False, diagnose=False)
