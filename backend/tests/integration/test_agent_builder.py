"""The eight-step builder: drafts, activation, capabilities, history, help and samples."""

import json
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app
from tests.integration.test_agents import DRAFT, listed, make
from tests.integration.test_api import Api, client

__all__ = ["client"]  # the fixture


def test_a_draft_needs_only_a_name_but_activating_needs_the_rest(client: TestClient) -> None:
    api = Api(client)
    assert api.send("POST", "/agents", {"name": "Idea"}).json()["status"] == "draft"
    refused = api.send("POST", "/agents", {"name": "Idea", "status": "active"})
    assert refused.status_code == 422
    assert "objective, greeting, instructions" in str(refused.json()["detail"])


def test_an_agent_saved_before_statuses_existed_still_loads(client: TestClient) -> None:
    from app.domain.agents import Agent

    left_out = ("status", "objective")  # the first version had neither
    old = {"id": "agent_1", **{k: v for k, v in DRAFT.items() if k not in left_out}}
    assert Agent.model_validate({**old, "enabled": True}).status == "active"
    assert Agent.model_validate({**old, "enabled": False}).status == "inactive"


def test_changed_instructions_are_kept_as_earlier_versions(client: TestClient) -> None:
    api = Api(client)
    agent = make(api)
    path = f"/agents/{agent['id']}"
    saved = api.send("PUT", path, {**DRAFT, "instructions": "Newer."}).json()
    assert [v["instructions"] for v in saved["history"]] == [DRAFT["instructions"]]
    again = api.send("PUT", path, {**DRAFT, "instructions": "Newer.", "name": "Other"}).json()
    assert len(again["history"]) == 1


def test_the_screen_gets_presets_and_described_voices(client: TestClient) -> None:
    body = listed(Api(client))
    assert "reminder" in [p["id"] for p in body["presets"]]
    english = body["voices"]["en-IN"]
    assert {"id", "name", "accent", "style"} == set(english[0])
    assert body["ai_help"] is False


def test_every_preset_can_be_activated_as_it_is(client: TestClient) -> None:
    api = Api(client)
    for preset in listed(api)["presets"]:
        if preset["id"] == "custom":
            continue
        response = api.send("POST", "/agents", {**preset["agent"], "status": "active"})
        assert response.status_code == 201, (preset["id"], response.text)


def test_instructions_can_be_written_from_the_earlier_steps(client: TestClient) -> None:
    api = Api(client)
    draft = {**DRAFT, "role": "Care coordinator", "capabilities": ["Cancel appointments"]}
    text = api.send("POST", "/agents/compile", draft).json()["instructions"]
    assert "Care coordinator" in text and DRAFT["objective"] in text
    assert "cancel" in text.lower() and "move" not in text.lower()


def test_text_is_taken_from_an_uploaded_document(client: TestClient) -> None:
    api = Api(client)
    response = client.post(
        "/agents/extract-text",
        files={"file": ("hours.txt", b"We open at nine.", "text/plain")},
        headers=api.auth,
    )
    assert response.json() == {"name": "hours.txt", "text": "We open at nine."}


def test_help_that_needs_a_key_says_which(client: TestClient) -> None:
    api = Api(client)
    draft = api.send("POST", "/agents/assist/draft", {"description": "A dentist"})
    assert draft.status_code == 409 and "AZURE_OPENAI" in draft.json()["detail"]
    sample = api.send("POST", "/agents/voice-sample", {"voice": "flux-rohan-en"})
    assert sample.status_code == 409 and "DEEPGRAM_API_KEY" in sample.json()["detail"]


def configured(handler: Any) -> Api:
    settings = load_settings(
        app_env="dev",
        mock_mode=True,
        deepgram_api_key="dg",
        azure_openai_endpoint="https://ai.example.test",
        azure_openai_api_key="az",
        azure_openai_deployment="small",
    )
    app = create_app(settings)
    app.state.vendor_transport = httpx2.MockTransport(handler)
    return Api(TestClient(app))


def test_a_voice_sample_comes_from_deepgram() -> None:
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, content=b"mp3")

    response = configured(answer).send("POST", "/agents/voice-sample", {"voice": "flux-rohan-en"})
    assert response.content == b"mp3" and response.headers["content-type"] == "audio/mpeg"
    assert seen[0].url.path == "/v2/speak" and seen[0].url.params["model"] == "flux-rohan-en"
    assert seen[0].headers["authorization"] == "Token dg"


@pytest.mark.parametrize("voice", ["nope", "../x"])
def test_only_listed_voices_are_sampled(voice: str) -> None:
    api = configured(lambda request: httpx2.Response(200))
    assert api.send("POST", "/agents/voice-sample", {"voice": voice}).status_code == 422


def test_a_draft_written_by_the_model_is_made_safe() -> None:
    written = {
        "name": "N" * 80,
        "description": "d",
        "role": "r",
        "objective": "o",
        "greeting": "Hi, your {service} on {date} is due.",
        "instructions": "Ask about {service} and {secret}.",
    }

    def answer(request: httpx2.Request) -> httpx2.Response:
        choice = {"message": {"content": json.dumps(written)}}
        return httpx2.Response(200, json={"choices": [choice]})

    api = configured(answer)
    result = api.send("POST", "/agents/assist/draft", {"description": "A dentist"}).json()
    assert len(result["name"]) == 50
    assert "{" not in result["greeting"]
    assert "{service}" in result["instructions"] and "{secret}" not in result["instructions"]


def test_a_model_that_fails_is_reported() -> None:
    api = configured(lambda request: httpx2.Response(500))
    response = api.send("POST", "/agents/assist/improve", {"instructions": "x", "request": "y"})
    assert response.status_code == 502
