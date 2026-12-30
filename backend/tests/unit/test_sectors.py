import re

import pytest
from pydantic import ValidationError

from app.core.sector_config import load_sectors
from app.domain.scripts import SCRIPT_KINDS
from app.domain.sectors import SectorConfig

SECTORS = load_sectors()
EVERY = sorted(SECTORS)

# PRODUCT.md, section 8: call before (hours), booking hours, identity check always on.
TABLE = {
    "hospital": (24, (9, 18), True),
    "dental": (24, (10, 19), True),
    "lab": (24, (7, 17), True),
    "salon": (4, (10, 20), False),
    "vehicle": (24, (9, 18), False),
    "home": (4, (8, 20), False),
}


def test_all_six_sectors_load() -> None:
    assert set(EVERY) == set(TABLE)


@pytest.mark.parametrize("name", EVERY)
def test_rules_match_the_product_document(name: str) -> None:
    lead, (opens, closes), health = TABLE[name]
    config = SECTORS[name]
    rules = config.rules()
    assert rules.calls.lead_hours == lead
    assert (rules.booking.opens, rules.booking.closes) == (opens, closes)
    assert config.health is health
    assert config.identity_check  # on by default everywhere
    assert (rules.calls.calls_from, rules.calls.calls_to) == (10, 19)
    assert rules.calls.days == rules.booking.days == frozenset(range(6))
    assert (rules.calls.max_tries, rules.calls.retry_wait_minutes) == (3, 60)


def variables(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


@pytest.mark.parametrize("name", EVERY)
def test_nine_scripts_in_both_languages_with_the_same_variables(name: str) -> None:
    scripts = SECTORS[name].scripts
    assert set(scripts) == set(SCRIPT_KINDS)
    for kind, text in scripts.items():
        assert re.search("[\u0900-\u097f]", text.hi), f"{kind}: Hindi is not in Devanagari"
        assert variables(text.hi) == variables(text.en), kind


@pytest.mark.parametrize("name", EVERY)
def test_every_service_has_instructions_in_both_languages(name: str) -> None:
    services = SECTORS[name].services
    assert len(services) == 4
    assert all(s.prep.en and re.search("[\u0900-\u097f]", s.prep.hi) for s in services)
    assert len(SECTORS[name].faqs) == 6


def test_no_sample_people_are_shipped() -> None:
    assert not any(config.staff for config in SECTORS.values())


def changed(**changes: object) -> dict[str, object]:
    return {**SECTORS["dental"].model_dump(), **changes}


def test_identity_check_cannot_be_switched_off_for_health() -> None:
    with pytest.raises(ValidationError, match="identity"):
        SectorConfig.model_validate(changed(identity_check=False))
    SectorConfig.model_validate({**SECTORS["salon"].model_dump(), "identity_check": False})


def test_a_script_with_an_unknown_variable_is_refused() -> None:
    scripts = SECTORS["dental"].model_dump()["scripts"]
    scripts["closing"]["en"] = "Bye {nmae}"
    with pytest.raises(ValidationError, match="nmae"):
        SectorConfig.model_validate(changed(scripts=scripts))


def test_a_missing_script_is_refused() -> None:
    scripts = SECTORS["dental"].model_dump()["scripts"]
    del scripts["closing"]
    with pytest.raises(ValidationError, match="closing"):
        SectorConfig.model_validate(changed(scripts=scripts))


@pytest.mark.parametrize(
    "changes", [{"booking_hours": (19, 10)}, {"calling_hours": (10, 10)}, {"open_days": []}]
)
def test_impossible_hours_are_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SectorConfig.model_validate(changed(**changes))
