"""Phone numbers set up in Settings: incoming routing, outgoing caller ID and the Plivo account."""

from types import SimpleNamespace
from typing import Any

import pytest

from tests.integration.test_plivo import BUSINESS, CUSTOMER, OWNER, Phone
from tests.integration.test_voice import PUBLIC

SECOND = "+918000000001"
DESK = "+919000000088"


def number(**changes: Any) -> dict[str, Any]:
    return {"number": BUSINESS, "label": "Front desk", "sector": "dental", **changes}


@pytest.fixture
def phone() -> Any:
    value = Phone(allowed_test_numbers=f"{CUSTOMER},{OWNER},{DESK}")
    value.app.state.calls.custom_agents = True  # as when the AZURE_OPENAI_ settings are filled in
    with value.client:
        yield value


def save(phone: Phone, *numbers: dict[str, Any], **changes: Any) -> Any:
    return phone.api.send("PUT", "/phone", {"numbers": list(numbers), **changes})


def agent(phone: Phone, name: str) -> str:
    draft = {
        "name": name,
        "status": "active",
        "objective": "Help the caller.",
        "greeting": f"This is {name}.",
        "instructions": "Be helpful.",
    }
    return str(phone.api.send("POST", "/agents", draft).json()["id"])


def test_numbers_are_saved_in_one_stored_form(phone: Phone) -> None:
    reply = save(phone, number(number="080 0000 0000", forward_to="90000 00088"))
    assert reply.status_code == 200, reply.text
    (saved,) = phone.api.get("/phone").json()["settings"]["numbers"]
    assert (saved["number"], saved["forward_to"]) == (BUSINESS, DESK)


@pytest.mark.parametrize(
    ("numbers", "changes"),
    [
        ([number(number="hello")], {}),
        ([number(), number()], {}),
        ([number(forward_to=BUSINESS)], {}),
        ([number()], {"caller_id": SECOND}),
        ([number(sector="bakery")], {}),
        ([number(agent="agent_missing")], {}),
        ([number(forward_to="+919111111111")], {}),  # not a test number
        ([number()], {"ring_timeout": 500}),
    ],
)
def test_bad_settings_are_refused(
    phone: Phone, numbers: list[dict[str, Any]], changes: dict[str, Any]
) -> None:
    assert save(phone, *numbers, **changes).status_code == 422
    assert phone.api.get("/phone").json()["settings"]["numbers"] == []


def test_only_an_admin_changes_phone_settings(phone: Phone) -> None:
    staff = type(phone.api)(phone.client, "staff")
    assert staff.send("PUT", "/phone", {"numbers": []}).status_code == 403
    assert staff.send("POST", "/phone/connect", {"number": BUSINESS}).status_code == 403


def test_a_number_rings_its_own_person_first(phone: Phone) -> None:
    save(phone, number(forward_to=DESK, ring_seconds=20))
    xml = phone.ring().text
    assert f"<Number>{DESK}</Number>" in xml and 'timeout="20"' in xml


def test_a_number_with_no_person_is_answered_by_its_agent(phone: Phone) -> None:
    mine = agent(phone, "Asha")
    save(phone, number(agent=mine))
    assert "<Stream" in phone.ring().text
    assert phone.live().conversation.transcript[0][1].endswith("This is Asha.")


def test_a_deleted_agent_falls_back_to_the_standard_script(phone: Phone) -> None:
    mine = agent(phone, "Asha")
    save(phone, number(agent=mine))
    phone.api.send("DELETE", f"/agents/{mine}")
    assert "<Stream" in phone.ring().text
    assert "Asha" not in phone.live().conversation.transcript[0][1]


def test_an_unanswered_forward_only_number_is_noted_for_a_call_back(phone: Phone) -> None:
    save(phone, number(forward_to=DESK, answer_with_agent=False))
    xml = phone.nobody_answers("919000000055").text
    assert "<Hangup" in xml and "<Stream" not in xml
    (record,) = phone.history()
    assert record["outcome"] == "callback_needed" and "+919000000055" in record["summary"]


def test_a_number_that_takes_no_calls_says_so(phone: Phone) -> None:
    save(phone, number(answer_with_agent=False))
    xml = phone.ring().text
    assert "<Speak>" in xml and "<Hangup" in xml
    assert phone.app.state.calls.live == {}


def test_a_number_not_in_settings_keeps_the_env_behaviour(phone: Phone) -> None:
    save(phone, number(number=SECOND, forward_to=DESK))
    assert f"<Number>{OWNER}</Number>" in phone.ring().text


def test_outgoing_calls_use_the_chosen_number_and_ring_time(phone: Phone) -> None:
    save(phone, number(), number(number=SECOND), caller_id=SECOND, ring_timeout=15)
    phone.api.send("POST", "/calls", {"appointment_id": phone.book()["id"]})
    (made,) = phone.plivo.made
    assert (made["from_"], made["ring_timeout"]) == (SECOND, 15)


class FakeAccount:
    """The parts of Plivo's REST client used to list numbers and connect one."""

    def __init__(self) -> None:
        self.apps = {
            "1": SimpleNamespace(
                app_id="1", app_name="other-app", answer_url="https://other.example/answer"
            )
        }
        self.used = {BUSINESS[1:]: "/v1/Account/MA/Application/1/"}
        self.numbers = SimpleNamespace(
            list=lambda **_: [
                SimpleNamespace(number=n, application=a) for n, a in self.used.items()
            ],
            update=self._point,
        )
        self.applications = SimpleNamespace(
            get=lambda ident: self.apps[ident],
            list=lambda **_: list(self.apps.values()),
            create=self._create,
            update=self._change,
        )

    def _create(self, **values: Any) -> Any:
        self.apps["2"] = SimpleNamespace(app_id="2", **values)
        return self.apps["2"]

    def _change(self, ident: str, **values: Any) -> None:
        self.apps[ident].__dict__.update(values)

    def _point(self, number: str, app_id: str) -> None:
        self.used[number] = f"/v1/Account/MA/Application/{app_id}/"


def test_a_saved_number_is_connected_to_this_app(phone: Phone) -> None:
    account = FakeAccount()
    phone.app.state.plivo_account = account
    (before,) = phone.api.get("/phone/account").json()
    assert (before["number"], before["app"], before["connected"]) == (BUSINESS, "other-app", False)

    assert phone.api.send("POST", "/phone/connect", {"number": BUSINESS}).status_code == 409
    save(phone, number())
    reply = phone.api.send("POST", "/phone/connect", {"number": BUSINESS})
    assert reply.status_code == 200, reply.text
    (after,) = phone.api.get("/phone/account").json()
    assert after["connected"] and after["answer_url"] == f"{PUBLIC}/webhooks/plivo/inbound"
    # The other application is left as it was.
    assert account.apps["1"].answer_url == "https://other.example/answer"


def test_without_a_provider_account_the_page_says_so() -> None:
    value = Phone(
        voice="simulated", plivo_auth_id=None, plivo_auth_token=None, plivo_phone_number=None
    )
    with value.client:
        view = value.api.get("/phone").json()
        assert view["account_ready"] is False and view["account_id"] == ""
        assert value.api.get("/phone/account").status_code == 409


def test_the_token_is_never_sent_to_the_page(phone: Phone) -> None:
    text = phone.api.get("/phone").text
    assert "p" * 32 not in text and "0" * 18 not in text


def test_a_number_is_not_connected_while_calls_are_simulated() -> None:
    value = Phone(voice="simulated")
    with value.client:
        value.app.state.plivo_account = account = FakeAccount()
        save(value, number())
        reply = value.api.send("POST", "/phone/connect", {"number": BUSINESS})
        assert reply.status_code == 409 and "VOICE=real" in reply.json()["detail"]
        assert account.used[BUSINESS[1:]].endswith("/Application/1/")
