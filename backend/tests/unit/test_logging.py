import json
import logging
import sys

import pytest

from app.core.logging import RedactingJsonFormatter, configure_logging, redact


@pytest.mark.parametrize(
    "text",
    [
        "+919876543210",
        "+91 98765 43210",
        "+91-98765-43210",
        "9876543210",
        "q=%2B919876543210",
        "Call 9876543210.",
    ],
)
def test_phone_numbers_are_removed(text: str) -> None:
    assert "43210" not in redact(text)


@pytest.mark.parametrize(
    "text",
    ["2026-12-30T10:15:00+05:30", "apt_01 took 812 ms", "delay=0.1234567890", "port 8000"],
)
def test_ordinary_numbers_are_kept(text: str) -> None:
    assert redact(text) == text


def test_secrets_and_phones_are_removed_from_exceptions() -> None:
    formatter = RedactingJsonFormatter(["key-123", "key-123-extended"])
    try:
        raise ValueError("bad key key-123-extended for +919876543210")
    except ValueError:
        record = logging.LogRecord(
            "test", logging.ERROR, __file__, 1, "failed with %s", ("key-123",), sys.exc_info()
        )
    message = json.loads(formatter.format(record))["message"]
    assert "key-123" not in message
    assert "extended" not in message
    assert "9876543210" not in message


def test_blanks_one_time_sign_in_codes_in_addresses() -> None:
    line = '"GET /auth/google/callback?state=abc.def&code=4/0Ab-x_y&scope=s HTTP/1.1" 303'
    cleaned = redact(line)
    assert "abc.def" not in cleaned and "4/0Ab-x_y" not in cleaned
    assert "scope=s HTTP/1.1" in cleaned


def test_blanks_a_number_inside_a_document_address() -> None:
    assert "919000000001" not in redact("/colls/customers/docs/optout_919000000001/")


def test_library_request_logs_are_switched_off() -> None:
    configure_logging()
    for name in ("azure.cosmos._cosmos_http_logging_policy", "httpx2"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO)


def test_the_voice_library_logs_through_the_same_filter(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from loguru import logger

    root = logging.getLogger()
    before = root.handlers[:], root.level
    try:
        configure_logging()
        logger.debug("a caller said something private")
        logger.warning("could not reach +919876543210")
        printed = capsys.readouterr()
    finally:
        root.handlers, root.level = before
    everything = printed.out + printed.err
    assert "private" not in everything
    assert "[phone]" in printed.out and "43210" not in everything
