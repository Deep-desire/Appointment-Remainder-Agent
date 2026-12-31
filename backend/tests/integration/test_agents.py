"""Custom agents: creating, changing and choosing them."""

from typing import Any

from fastapi.testclient import TestClient

from tests.integration.test_api import Api, client

__all__ = ["client"]  # the fixture

DRAFT: dict[str, Any] = {
    "name": "Reminder agent",
    "language": "en-IN",
    "voice": "flux-rohan-en",
    "speed": 1.0,
    "greeting": "Hello {customer_name}, this is {business}.",
    "instructions": "Remind the customer about {service} and ask them to confirm.",
    "objective": "Get the appointment confirmed.",
    "status": "active",
}


def make(api: Api, **changes: Any) -> dict[str, Any]:
    response = api.send("POST", "/agents", {**DRAFT, **changes})
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def listed(api: Api) -> dict[str, Any]:
    body: dict[str, Any] = api.get("/agents").json()
    return body


def test_an_admin_creates_changes_and_deletes_an_agent(client: TestClient) -> None:
    api = Api(client)
    agent = make(api)
    assert listed(api)["agents"] == [agent]
    assert agent["status"] == "active" and agent["max_minutes"] == 5

    path = f"/agents/{agent['id']}"
    changed = api.send("PUT", path, {**DRAFT, "name": "New"})
    assert changed.json()["name"] == "New"

    assert api.send("DELETE", path).status_code == 204
    assert listed(api)["agents"] == []
    assert api.send("DELETE", path).status_code == 404


def test_only_an_admin_may_change_agents(client: TestClient) -> None:
    assert Api(client, "staff").send("POST", "/agents", DRAFT).status_code == 403


def test_the_voices_offered_match_the_language(client: TestClient) -> None:
    api = Api(client)
    voices = listed(api)["voices"]
    assert "flux-arjun-hi" in [v["id"] for v in voices["hi-IN"]]
    assert "flux-rohan-en" in [v["id"] for v in voices["en-IN"]]
    wrong = api.send("POST", "/agents", {**DRAFT, "voice": "flux-arjun-hi"})
    assert wrong.status_code == 422
    fast = api.send(
        "POST",
        "/agents",
        {**DRAFT, "language": "hi-IN", "voice": "flux-arjun-hi", "speed": 1.3},
    )
    assert fast.status_code == 422


def test_the_greeting_cannot_reveal_the_booking(client: TestClient) -> None:
    api = Api(client)
    refused = api.send("POST", "/agents", {**DRAFT, "greeting": "Your {service} is due."})
    assert refused.status_code == 422
    assert "{service}" in str(refused.json()["detail"])


def test_choosing_who_takes_calls_and_deleting_clears_the_choice(client: TestClient) -> None:
    api = Api(client)
    agent = make(api)
    body = {"outgoing": agent["id"], "incoming": agent["id"]}
    assert api.send("PUT", "/agents/assignments", body).status_code == 200
    assert listed(api)["outgoing"] == agent["id"]

    unknown = {"outgoing": "agent_nope", "incoming": None}
    response = api.send("PUT", "/agents/assignments", unknown)
    assert response.status_code == 404

    api.send("DELETE", f"/agents/{agent['id']}")
    assert listed(api)["outgoing"] is None and listed(api)["incoming"] is None
