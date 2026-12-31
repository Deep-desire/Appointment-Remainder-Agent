"""Help while writing an agent: Azure OpenAI for text, Deepgram for voice samples."""

import json

import httpx2

from app.core.azure_openai import chat_request

TIMEOUT_SECONDS = 40.0
SPEAK_URL = "https://api.deepgram.com/v2/speak"  # Flux voices


class VendorError(Exception):
    pass


async def ask_model(
    endpoint: str,
    deployment: str,
    api_version: str,
    key: str,
    instruction: str,
    words: str,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> dict[str, object]:
    """The model's answer as a JSON object."""
    url, extra = chat_request(endpoint, deployment, api_version)
    body = {
        **extra,
        "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": words},
        ],
        "response_format": {"type": "json_object"},
    }
    try:
        async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            reply = await client.post(url, json=body, headers={"api-key": key})
            reply.raise_for_status()
            answer = json.loads(reply.json()["choices"][0]["message"]["content"])
            if not isinstance(answer, dict):
                raise VendorError("The model did not answer as expected.")
            return answer
    except (httpx2.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        raise VendorError(f"Azure OpenAI did not answer ({type(error).__name__}).") from None


async def speak(
    key: str, voice: str, text: str, transport: httpx2.AsyncBaseTransport | None = None
) -> bytes:
    """One MP3 sample of a voice."""
    try:
        async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            reply = await client.post(
                SPEAK_URL,
                params={"model": voice, "encoding": "mp3"},
                json={"text": text},
                headers={"Authorization": f"Token {key}"},
            )
            reply.raise_for_status()
            return reply.content
    except httpx2.HTTPError as error:
        raise VendorError(f"Deepgram did not answer ({type(error).__name__}).") from None
