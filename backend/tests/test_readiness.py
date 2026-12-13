import pytest
from fastapi.testclient import TestClient

from app.api.v1 import ready
from app.core.config import Settings
from app.core.resources import Resources
from app.main import create_app


async def ok(resources: Resources) -> None:
    return None


async def broken(resources: Resources) -> None:
    raise RuntimeError("secret-value")


def test_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ready, "check_database", ok)
    monkeypatch.setattr(ready, "check_redis", ok)
    with TestClient(create_app(Settings(app_env="test"))) as client:
        assert client.get("/api/v1/ready").json() == {"status": "ready"}


@pytest.mark.parametrize("name", ["database", "redis"])
def test_one_failure_gives_503(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(ready, "check_database", ok)
    monkeypatch.setattr(ready, "check_redis", ok)
    monkeypatch.setattr(ready, f"check_{name}", broken)
    with TestClient(create_app(Settings(app_env="test"))) as client:
        response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json()["error"]["message"] == f"Unavailable: {name}"
    assert "secret-value" not in response.text


def test_unreachable_services_keep_liveness() -> None:
    settings = Settings(app_env="test", postgres_port=1, redis_port=1)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/ready").status_code == 503
        assert client.get("/api/v1/health").status_code == 200


def test_connection_error_is_safe() -> None:
    app = create_app(Settings(app_env="test"))

    @app.get("/down")
    async def down() -> None:
        raise ConnectionError("secret-value")

    response = TestClient(app).get("/down")
    assert response.status_code == 503
    assert "secret-value" not in response.text


def test_password_is_masked() -> None:
    settings = Settings.model_validate({"postgres_password": "p@ss:word"})
    assert "p@ss" not in repr(settings)
    assert "p@ss" not in str(settings.database_url)
    assert settings.database_url.password == "p@ss:word"  # noqa: S105
