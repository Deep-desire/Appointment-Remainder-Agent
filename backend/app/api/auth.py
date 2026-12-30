from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.auth import User, current_user, issue_token
from app.core.config import Settings
from app.schemas.api import LoginRequest, Me, Session

router = APIRouter(tags=["auth"])


@router.post("/auth/dev-login", operation_id="devLogin")
def dev_login(body: LoginRequest, request: Request) -> Session:
    settings: Settings = request.app.state.settings
    if not settings.dev_login_enabled:
        raise HTTPException(404, "Not found")
    token = issue_token(User(body.email, body.role), request.app.state.secret)
    return Session(email=body.email, role=body.role, token=token)


@router.get("/me", operation_id="getMe")
def me(user: Annotated[User, Depends(current_user)]) -> Me:
    return Me(email=user.email, role=user.role)
