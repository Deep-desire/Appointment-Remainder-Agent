from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app


def client() -> TestClient:
    return TestClient(create_app(load_settings(app_env="dev", mock_mode=True)))


def test_health() -> None:
    response = client().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "app_env": "dev", "mock_mode": True}


def test_only_the_frontend_origin_is_allowed() -> None:
    allowed = client().get("/health", headers={"Origin": "http://localhost:5173"})
    other = client().get("/health", headers={"Origin": "http://evil.example"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in other.headers
