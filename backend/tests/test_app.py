import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(app_env="test")))


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"]


def test_unsafe_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "bad id!"})
    assert response.headers["x-request-id"] != "bad id!"


def test_error_envelope(client: TestClient) -> None:
    error = client.get("/missing").json()["error"]
    assert error["code"] == "http_error"
    assert error["request_id"]


def test_unhandled_error_hides_details() -> None:
    app = create_app(Settings(app_env="test"))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret-value")

    response = TestClient(app).get("/boom")
    assert response.status_code == 500
    assert "secret-value" not in response.text


def test_wildcard_cors_rejected() -> None:
    with pytest.raises(ValueError):
        create_app(Settings(allowed_origins="*"))
