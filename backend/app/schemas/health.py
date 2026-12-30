from typing import Literal

from pydantic import BaseModel

from app.core.config import AppEnv


class Health(BaseModel):
    status: Literal["ok"]
    app_env: AppEnv
    mock_mode: bool
