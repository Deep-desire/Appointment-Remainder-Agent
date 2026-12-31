from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.auth import User, current_user, issue_token
from app.core.config import LOCAL_HOSTS, Settings
from app.schemas.api import LoginRequest, Me, Session, SignInConfig

router = APIRouter(tags=["auth"])


@router.get("/auth/config", operation_id="getSignInConfig")
def sign_in_config(request: Request) -> SignInConfig:
    """What the web app needs before anyone is signed in. Neither ID is a secret."""
    settings: Settings = request.app.state.settings
    if settings.dev_login_enabled:
        return SignInConfig(mode="dev")
    return SignInConfig(
        mode="entra",
        tenant_id=settings.entra_tenant_id,
        client_id=settings.entra_client_id,
    )


@router.post("/auth/dev-login", operation_id="devLogin")
def dev_login(body: LoginRequest, request: Request) -> Session:
    settings: Settings = request.app.state.settings
    # A tunnel for the phone provider must not open the passwordless login to the internet.
    outside = settings.is_reached_from_outside and (
        request.url.hostname not in LOCAL_HOSTS or "x-forwarded-for" in request.headers
    )
    if not settings.dev_login_enabled or outside:
        raise HTTPException(404, "Not found")
    token = issue_token(User(body.email, body.role), request.app.state.secret)
    return Session(email=body.email, role=body.role, token=token)


@router.get("/me", operation_id="getMe")
def me(user: Annotated[User, Depends(current_user)]) -> Me:
    return Me(email=user.email, role=user.role)
