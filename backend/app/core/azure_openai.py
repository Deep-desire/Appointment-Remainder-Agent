"""Where a chat request to Azure OpenAI goes, for either form of endpoint."""

from urllib.parse import urlsplit


def chat_request(endpoint: str, deployment: str, api_version: str) -> tuple[str, dict[str, str]]:
    """The address, and what the request body must add."""
    parts = urlsplit(endpoint)
    # The v1 address is shown with an operation on the end, such as /openai/v1/responses.
    if "/openai/v1" in parts.path:
        url = f"{parts.scheme}://{parts.netloc}/openai/v1/chat/completions"
        return url, {"model": deployment}
    base = endpoint.rstrip("/")
    url = f"{base}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    return url, {}
