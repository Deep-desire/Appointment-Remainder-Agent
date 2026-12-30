import pytest

from app.domain.phones import normalise_phone


@pytest.mark.parametrize(
    "raw",
    [
        "+919876543210",
        "+91 98765 43210",
        "98765-43210",
        "09876543210",
        "919876543210",
        "0091 98765 43210",
        "(+91) 98765 43210",
    ],
)
def test_every_way_of_writing_an_indian_number_gives_one_form(raw: str) -> None:
    assert normalise_phone(raw) == "+919876543210"


def test_other_countries_keep_their_code() -> None:
    assert normalise_phone("+1 (415) 555-0100") == "+14155550100"


@pytest.mark.parametrize("raw", ["", None, "12345", "call me", "98765 4321x", "+0123456789"])
def test_unusable_numbers_are_rejected(raw: str | None) -> None:
    assert normalise_phone(raw) is None
