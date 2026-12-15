import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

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


def test_auth_session_requires_cookie_or_bearer(client: TestClient) -> None:
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 401


def test_security_headers_on_normal_response(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors" in response.headers["content-security-policy"]


def test_openapi_contains_review_auth_and_webhook_paths(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/v1/reviews" in paths
    assert "/api/v1/reviews/{review_id}/findings" in paths
    assert "/api/v1/auth/github/login" in paths
    assert "/api/v1/webhooks/github" in paths


def test_auth_session_accepts_valid_access_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    import uuid

    from app.auth import create_access_token, get_current_user
    from app.core import config
    from app.db.session import get_session

    settings = Settings(app_env="test")
    settings.jwt_secret = SecretStr("a" * 32)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    app = create_app(settings)
    user_id = uuid.uuid4()

    class FakeSession:
        async def get(self, model: object, key: object) -> object:
            del model, key
            return type(
                "UserRow",
                (),
                {"id": user_id, "username": "octocat", "avatar_url": None},
            )()

    async def fake_get_session() -> FakeSession:
        return FakeSession()

    async def fake_current_user() -> dict[str, str]:
        return {"id": str(user_id)}

    app.dependency_overrides[get_session] = fake_get_session
    app.dependency_overrides[get_current_user] = fake_current_user
    token = create_access_token(str(user_id), "a" * 32)
    with TestClient(app) as client:
        client.cookies.set("codeguard_access_token", token)
        response = client.get("/api/v1/auth/session")
    assert response.status_code == 200


def test_github_login_returns_503_without_credentials() -> None:
    app = create_app(Settings(app_env="test", github_oauth_client_id=""))
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/github/login")
    assert response.status_code == 503


def test_logout_clears_auth_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(Settings(app_env="test"))

    async def override_resources() -> None:
        return None

    with TestClient(app) as client:
        client.cookies.set("codeguard_access_token", "test")
        client.cookies.set("codeguard_refresh_token", "test")
        response = client.post(
            "/api/v1/auth/logout",
            json={},
            headers={"Authorization": "Bearer test"},
        )
    assert response.status_code == 200
    assert "codeguard_access_token" in response.headers.get("set-cookie", "")
    assert "codeguard_refresh_token" in response.headers.get("set-cookie", "")
