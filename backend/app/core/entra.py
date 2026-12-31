"""Checks access tokens from Microsoft Entra ID (single tenant, v2.0 tokens).

The role is one of the app roles Admin, Staff or Viewer, assigned in Entra.
"""

from collections.abc import Callable
from typing import Any

import jwt
from fastapi import HTTPException

from app.core.auth import Role, User

SCOPE = "access_as_user"


class EntraVerifier:
    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        signing_key: Callable[[str], Any] | None = None,
    ) -> None:
        self._tenant = tenant_id
        self._audiences = [client_id, f"api://{client_id}"]
        self._issuer = f"https://login.microsoftonline.com/{tenant_id}/v2.0"
        if signing_key is None:
            # Fetches Microsoft's public keys and keeps them; a new key ID fetches again.
            keys = jwt.PyJWKClient(
                f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys",
                cache_keys=True,
                timeout=10,
            )
            signing_key = lambda token: keys.get_signing_key_from_jwt(token).key  # noqa: E731
        self._signing_key = signing_key

    def user(self, token: str) -> User | None:
        """None if the token is not good. Raises 403 for a good token with no role."""
        try:
            claims = jwt.decode(
                token,
                self._signing_key(token),
                algorithms=["RS256"],
                audience=self._audiences,
                issuer=self._issuer,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError:
            return None
        if claims.get("tid") != self._tenant or SCOPE not in str(claims.get("scp", "")).split():
            return None
        held = {str(r).lower() for r in claims.get("roles", [])}
        role = next((r for r in (Role.ADMIN, Role.STAFF, Role.VIEWER) if r in held), None)
        if not role:
            raise HTTPException(403, "Your account has no role for this app. Ask an admin.")
        email = claims.get("preferred_username") or claims.get("email") or claims.get("oid")
        return User(str(email), role)
