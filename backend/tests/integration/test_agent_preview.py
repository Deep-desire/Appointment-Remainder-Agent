"""The browser test is a patient with an appointment calling in."""

from types import SimpleNamespace
from typing import Any

from app.api.agents import _practice
from app.core.config import load_settings
from app.domain.agents import AgentDraft
from app.main import create_app

DRAFT = {"name": "Desk", "greeting": "Hello. Am I speaking with {customer_name}?"}


async def test_the_preview_is_an_incoming_call_from_a_known_patient() -> None:
    app = create_app(load_settings(app_env="dev", mock_mode=True))
    socket: Any = SimpleNamespace(app=app)
    talk = await _practice(socket, {"sector": "hospital", "agent": DRAFT})
    assert talk.incoming and talk.has_booking
    assert "The person called us." in talk.prompt()
    assert "Asha Sample" in talk.transcript[0][1]


def test_an_agent_saved_with_a_model_choice_still_loads() -> None:
    saved = AgentDraft.model_validate({**DRAFT, "model": "gpt-4o-mini", "temperature": 0.4})
    assert "model" not in saved.model_dump() and "temperature" not in saved.model_dump()
