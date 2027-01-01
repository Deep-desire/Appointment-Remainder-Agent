"""Logging that blanks phone numbers and configured secrets: JSON lines, or readable lines.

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

# What was said on a call, and what was asked of the agent's tools. Personal data: this logger
# is switched on only for readable logs, which production never has.
WORDS = "app.words"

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

    def _clean(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + self.formatException(record.exc_info)
        return redact(message, self._secrets)

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": self._clean(record),
            },
            ensure_ascii=False,
        )


class ReadableFormatter(RedactingJsonFormatter):
    """One short line for a person watching the terminal."""

    def format(self, record: logging.LogRecord) -> str:
        at = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
        source = record.name.rsplit(".", 1)[-1]
        if record.name.startswith("uvicorn"):
            source = "server"  # uvicorn calls its ordinary logger "error"
        return f"{at} {record.levelname:<7} {source:<14} {self._clean(record)}"


def _not_a_preflight(record: logging.LogRecord) -> bool:
    """The browser's OPTIONS checks say nothing and bury the lines that do."""
    return not (record.name == "uvicorn.access" and '"OPTIONS ' in record.getMessage())


def configure_logging(
    secrets: Iterable[str] = (), level: int = logging.INFO, *, readable: bool = False
) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter((ReadableFormatter if readable else RedactingJsonFormatter)(secrets))
    if readable:
        handler.addFilter(_not_a_preflight)
    logging.getLogger(WORDS).setLevel(logging.NOTSET if readable else logging.WARNING)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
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
