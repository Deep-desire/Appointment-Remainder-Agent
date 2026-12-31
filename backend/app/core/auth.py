"""Who is asking, and what their role allows.

Either a session token from the development login, or (when `app.state.entra` is set) an access
token from Microsoft Entra ID.
"""

import base64
import binascii
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

SESSION_SECONDS = 8 * 3600


class Role(StrEnum):
    VIEWER = "viewer"
    STAFF = "staff"
    ADMIN = "admin"


_LEVEL = {Role.VIEWER: 0, Role.STAFF: 1, Role.ADMIN: 2}


@dataclass(frozen=True)
class User:
    email: str
    role: Role


def _signature(payload: bytes, secret: bytes) -> str:
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def issue_token(user: User, secret: bytes) -> str:
    claims = {"email": user.email, "role": user.role, "exp": int(time.time()) + SESSION_SECONDS}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode())
    return f"{payload.decode()}.{_signature(payload, secret)}"


def read_token(token: str, secret: bytes) -> User | None:
    payload, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _signature(payload.encode(), secret).encode()):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
        if claims["exp"] < time.time():
            return None
        return User(claims["email"], Role(claims["role"]))
    except (binascii.Error, ValueError, KeyError):
        return None


_bearer = HTTPBearer(auto_error=False)


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    user: User | None = None
    if credentials and request.app.state.entra:
        user = request.app.state.entra.user(credentials.credentials)
    elif credentials:
        user = read_token(credentials.credentials, request.app.state.secret)
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return user


def require(role: Role) -> Callable[[User], User]:
    def check(user: Annotated[User, Depends(current_user)]) -> User:
        if _LEVEL[user.role] < _LEVEL[role]:
            raise HTTPException(403, "Your role does not allow this.")
        return user

    return check


def issue_state(claims: dict[str, str], secret: bytes) -> str:
    """Signed, short-lived data that a sign-in elsewhere carries there and back."""
    body = {**claims, "exp": int(time.time()) + 600}
    payload = base64.urlsafe_b64encode(json.dumps(body).encode())
    return f"{payload.decode()}.{_signature(b'state:' + payload, secret)}"


def read_state(state: str, secret: bytes) -> dict[str, str] | None:
    payload, _, signature = state.partition(".")
    expected = _signature(b"state:" + payload.encode(), secret)
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        return None
    claims = json.loads(base64.urlsafe_b64decode(payload))
    return None if claims.pop("exp") < time.time() else claims
