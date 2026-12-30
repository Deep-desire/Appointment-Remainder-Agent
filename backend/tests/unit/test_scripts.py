from app.domain.scripts import render, unknown_variables


def test_known_variables_are_filled_and_spaces_tidied() -> None:
    assert render("Hello {name}. {prep} Bye.", {"name": "Asha", "prep": ""}) == "Hello Asha. Bye."


def test_unfilled_variables_stay_visible() -> None:
    assert render("At {time}", {}) == "At {time}"


def test_unknown_variables_are_reported() -> None:
    assert unknown_variables("{name} {nmae} {slots} {}") == ["{nmae}", "{}"]
