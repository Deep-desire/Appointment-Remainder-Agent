"""Azure shows two forms of endpoint; both must lead to the right address."""

from app.core.azure_openai import chat_request

OLD = "https://name.openai.azure.com/"
NEW = "https://name.services.ai.azure.com/openai/v1/responses"


def test_a_resource_address_names_the_deployment_in_the_path() -> None:
    url, extra = chat_request(OLD, "small", "2024-10-21")
    assert url == (
        "https://name.openai.azure.com/openai/deployments/small/chat/completions"
        "?api-version=2024-10-21"
    )
    assert extra == {}


def test_a_v1_address_names_the_model_in_the_body() -> None:
    url, extra = chat_request(NEW, "small", "2024-10-21")
    assert url == "https://name.services.ai.azure.com/openai/v1/chat/completions"
    assert extra == {"model": "small"}
