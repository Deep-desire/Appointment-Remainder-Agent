"""Point the Plivo number's incoming calls at this app.

    python scripts/setup_plivo.py            show what the number does now (changes nothing)
    python scripts/setup_plivo.py --apply    send its incoming calls to PUBLIC_BASE_URL

Run it again whenever PUBLIC_BASE_URL changes (a free tunnel's address changes on restart).
"""

import sys
from typing import Any
from urllib.parse import urlsplit

from plivo.exceptions import PlivoRestError

from app.core.config import LOCAL_HOSTS, ConfigError, load_settings
from app.domain.phones import normalise_phone
from app.integrations.plivo_account import connect
from app.telephony.plivo import plivo_client


def _current(client: Any, number: str) -> str | None:
    """The ID of the application the number uses now, if any."""
    details = client.numbers.get(number=number)
    # Plivo gives it as a path: /v1/Account/<id>/Application/<app id>/
    parts = str(getattr(details, "application", "") or "").rstrip("/").split("/")
    return parts[-1] if parts[-1:] != [""] else None


def main(arguments: list[str]) -> int:
    try:
        settings = load_settings()
    except ConfigError as error:
        print(error)
        return 1
    number = normalise_phone(settings.plivo_phone_number)
    if not (settings.plivo_auth_id and settings.plivo_auth_token and number):
        print("Set PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN and PLIVO_PHONE_NUMBER in .env first.")
        return 1
    client = plivo_client(settings)
    plivo_number = number.lstrip("+")
    try:
        app_id = _current(client, plivo_number)
        if app_id:
            app = client.applications.get(app_id)
            print(f"The number uses the application '{app.app_name}'.")
            print(f"Incoming calls go to: {app.answer_url}")
        else:
            print("The number is not connected to any application.")

        if "--apply" not in arguments:
            print("Nothing was changed. Add --apply to send incoming calls to this app.")
            return 0
        public = settings.public_base_url.rstrip("/")
        if urlsplit(public).scheme != "https" or urlsplit(public).hostname in LOCAL_HOSTS:
            print("PUBLIC_BASE_URL must be your public https address (for example from ngrok).")
            return 1
        url = connect(client, plivo_number, public)
    except PlivoRestError as error:
        print(f"Plivo refused: {type(error).__name__}: {error}")
        return 1
    print(f"Done. Incoming calls now go to {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
