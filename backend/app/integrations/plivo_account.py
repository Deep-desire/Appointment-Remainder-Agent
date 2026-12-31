"""The Plivo account's numbers, and pointing one at this app. The library is blocking."""

from typing import Any, NamedTuple

APP_NAME = "appointment-reminder-agent"


class AccountNumber(NamedTuple):
    number: str
    app: str  # the Plivo application that takes its calls, "" if none
    answer_url: str


def inbound_url(public_url: str) -> str:
    return f"{public_url.rstrip('/')}/webhooks/plivo/inbound"


def _application(client: Any, path: str | None) -> Any:
    # Plivo gives it as a path: /v1/Account/<id>/Application/<app id>/
    parts = str(path or "").rstrip("/").split("/")
    return client.applications.get(parts[-1]) if parts[-1] else None


def numbers(client: Any) -> list[AccountNumber]:
    found = []
    for item in client.numbers.list(limit=20):
        app = _application(client, getattr(item, "application", None))
        found.append(
            AccountNumber(
                "+" + str(item.number).lstrip("+"),
                str(app.app_name) if app else "",
                str(app.answer_url or "") if app else "",
            )
        )
    return found


def connect(client: Any, number: str, public_url: str) -> str:
    """Send the number's incoming calls here, through our own application.

    Nothing else set up in Plivo is overwritten; the number only moves to our application.
    """
    url = inbound_url(public_url)
    urls = {
        "answer_url": url,
        "answer_method": "POST",
        "hangup_url": url + "/hangup",
        "hangup_method": "POST",
    }
    ours = next((a for a in client.applications.list(limit=20) if a.app_name == APP_NAME), None)
    if ours:
        client.applications.update(ours.app_id, **urls)
        target = ours.app_id
    else:
        target = client.applications.create(app_name=APP_NAME, **urls).app_id
    client.numbers.update(number.lstrip("+"), app_id=target)
    return url
