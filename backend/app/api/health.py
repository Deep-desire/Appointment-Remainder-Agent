from fastapi import APIRouter, Request

from app.core.config import Settings
from app.schemas.health import Health

router = APIRouter(tags=["health"])


@router.get("/health", operation_id="getHealth")
def get_health(request: Request) -> Health:
    settings: Settings = request.app.state.settings
    return Health(status="ok", app_env=settings.app_env, mock_mode=settings.mock_mode)
