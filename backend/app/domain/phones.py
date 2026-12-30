"""One stored form for every phone number, so that opt-out cannot be dodged by formatting."""

import re

INDIA = "91"
_ALLOWED = re.compile(r"[\d\s()\-.+]+")


def normalise_phone(raw: str | None) -> str | None:
    """Return +<country><number>, or None if the text is not a usable number.

    A number without a country code is taken to be Indian.
    """
    text = (raw or "").strip()
    if not _ALLOWED.fullmatch(text):
        return None
    digits = re.sub(r"\D", "", text)
    international = text.lstrip("( ").startswith("+")
    if not international:
        if digits.startswith("00"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = INDIA + digits[1:]
        elif len(digits) == 10 and digits[0] in "6789":
            digits = INDIA + digits
        elif not (len(digits) == 12 and digits.startswith(INDIA)):
            return None
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    return "+" + digits
