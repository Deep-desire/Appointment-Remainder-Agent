"""Work-email sign-in. Tokens are signed here with a throwaway key; Microsoft is not contacted."""

import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.core.entra import EntraVerifier
from app.main import create_app
from tests.unit.test_config import SECRET

TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(signed_with: Any = KEY, **changes: Any) -> str:
    claims = {
        "iss": ISSUER,
        "aud": CLIENT,
        "tid": TENANT,
        "exp": int(time.time()) + 600,
        "scp": "access_as_user",
        "roles": ["Staff"],
        "preferred_username": "person@example.com",
        **changes,
    }
    return jwt.encode(
        {k: v for k, v in claims.items() if v is not None}, signed_with, algorithm="RS256"
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = load_settings(
        app_env="dev", mock_mode=True, entra_tenant_id=TENANT, entra_client_id=CLIENT,
        sign_in="entra", app_secret=SECRET,
    )  # fmt: skip
    app = create_app(settings)
    app.state.entra = EntraVerifier(TENANT, CLIENT, signing_key=lambda _: KEY.public_key())
    return TestClient(app)


def me(client: TestClient, value: str) -> Any:
    return client.get("/me", headers={"Authorization": f"Bearer {value}"})


def test_the_web_app_is_told_how_to_sign_in(client: TestClient) -> None:
    assert client.get("/auth/config").json() == {
        "mode": "entra",
        "tenant_id": TENANT,
        "client_id": CLIENT,
    }


def test_there_is_no_development_login(client: TestClient) -> None:
    body = {"email": "a@example.com", "role": "admin"}
    assert client.post("/auth/dev-login", json=body).status_code == 404


def test_the_role_comes_from_the_token(client: TestClient) -> None:
    assert me(client, token()).json() == {"email": "person@example.com", "role": "staff"}
    assert me(client, token(roles=["Viewer", "Admin"])).json()["role"] == "admin"


@pytest.mark.parametrize(
    "bad",
    [
        {"signed_with": OTHER_KEY},
        {"aud": "another-app"},
        {"iss": "https://login.microsoftonline.com/another/v2.0"},
        {"tid": "another"},
        {"exp": 1},
        {"exp": None},
        {"scp": None},
        {"scp": "something_else"},
    ],
)
def test_a_wrong_token_is_refused(client: TestClient, bad: dict[str, Any]) -> None:
    assert me(client, token(**bad)).status_code == 401


def test_someone_with_no_role_gets_nothing(client: TestClient) -> None:
    reply = me(client, token(roles=None))
    assert reply.status_code == 403 and "role" in reply.json()["detail"]


def test_entra_sign_in_needs_its_two_ids() -> None:
    with pytest.raises(Exception, match="ENTRA_CLIENT_ID"):
        load_settings(app_env="dev", mock_mode=True, sign_in="entra")
