from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, Response
from pydantic import SecretStr

from app import auth
from app.api.v1 import auth as auth_api
from app.models import RefreshToken, User
from app.services.oauth_state import OAUTH_STATE_COOKIE

TEST_SECRET = "synthetic-auth-api-test-secret"  # noqa: S105
GITHUB_SECRET = "synthetic-github-client-secret"  # noqa: S105
GITHUB_TOKEN = "synthetic-github-access-token"  # noqa: S105
OAUTH_STATE = "a" * 43
OAUTH_CODE = "synthetic-oauth-code"
USER_ID = UUID("10000000-0000-4000-8000-000000000001")


@pytest.fixture
def settings() -> SimpleNamespace:
    return SimpleNamespace(
        github_oauth_client_id="synthetic-client-id",
        github_oauth_client_secret=SecretStr(GITHUB_SECRET),
        github_oauth_redirect_uri=("http://localhost:3000/backend/api/v1/auth/github/callback"),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_access_minutes=30,
        jwt_refresh_days=30,
        allowed_origins="http://localhost:3000",
        app_env="development",
    )


@pytest.fixture
def redis() -> Mock:
    redis = Mock()
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=True)
    redis.delete = AsyncMock(return_value=1)
    redis.getdel = AsyncMock(return_value=None)
    return redis


@pytest.fixture
def request_mock(
    settings: SimpleNamespace,
    redis: Mock,
) -> Mock:
    request = Mock()
    request.cookies = {
        OAUTH_STATE_COOKIE: OAUTH_STATE,
    }
    request.headers = {}

    request.app = SimpleNamespace(
        state=SimpleNamespace(
            settings=settings,
            resources=SimpleNamespace(redis=redis),
        )
    )

    return request


@pytest.fixture
def session() -> Mock:
    session = Mock()
    session.get = AsyncMock(return_value=None)
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    session.add = Mock()

    return session


@pytest.fixture
def profile() -> dict[str, Any]:
    return {
        "id": 100,
        "login": "synthetic-user",
        "email": "synthetic@example.com",
        "avatar_url": "https://example.com/avatar.png",
    }


@pytest.fixture
def user_row() -> User:
    return User(
        id=USER_ID,
        github_id=100,
        username="synthetic-user",
        email="synthetic@example.com",
        avatar_url="https://example.com/avatar.png",
        is_active=True,
    )


@pytest.fixture
def oauth(
    monkeypatch: pytest.MonkeyPatch,
    profile: dict[str, Any],
    redis: Mock,
) -> SimpleNamespace:
    redis.getdel.return_value = b"1"

    exchange = AsyncMock(return_value=GITHUB_TOKEN)

    client = Mock()
    client.get_user = AsyncMock(return_value=profile)

    factory = Mock(return_value=client)

    monkeypatch.setattr(
        auth_api,
        "exchange_oauth_code",
        exchange,
    )

    monkeypatch.setattr(
        auth_api,
        "GitHubClient",
        factory,
    )

    return SimpleNamespace(
        exchange=exchange,
        client=client,
        factory=factory,
    )


def make_access_token() -> str:
    return auth.create_access_token(
        str(USER_ID),
        TEST_SECRET,
    )


def make_refresh_token() -> str:
    return auth.create_refresh_token(
        str(USER_ID),
        TEST_SECRET,
    )


def make_stored_refresh(
    token: str,
    revoked: bool = False,
    expired: bool = False,
) -> RefreshToken:
    now = datetime.now(UTC)

    return RefreshToken(
        id=uuid4(),
        user_id=USER_ID,
        token_hash=auth.refresh_token_hash(token),
        expires_at=(now - timedelta(days=1) if expired else now + timedelta(days=30)),
        revoked_at=now if revoked else None,
    )


def response_cookies(
    response: Response,
) -> SimpleCookie:
    cookies = SimpleCookie()

    for name, value in response.raw_headers:
        if name.lower() == b"set-cookie":
            cookies.load(value.decode())

    return cookies


def invoke_callback(
    request: Mock,
    session: Mock,
) -> Response:
    return asyncio.run(
        auth_api.github_callback(
            request,
            OAUTH_CODE,
            OAUTH_STATE,
            session,
        )
    )


def invoke_refresh(
    request: Mock,
    session: Mock,
    token: str,
) -> dict[str, str]:
    return asyncio.run(
        auth_api.refresh(
            request,
            auth_api.RefreshRequest(
                refresh_token=token,
            ),
            session,
        )
    )


def invoke_logout(
    request: Mock,
    token: str | None = None,
) -> tuple[dict[str, str], Response]:
    response = Response()

    result = asyncio.run(
        auth_api.logout(
            request,
            auth_api.LogoutRequest(
                refresh_token=token,
            ),
            response,
        )
    )

    return result, response


def test_auth_session_returns_user(
    session: Mock,
    user_row: User,
) -> None:
    session.get.return_value = user_row

    result = asyncio.run(
        auth_api.auth_session(
            {"id": str(USER_ID)},
            session,
        )
    )

    assert result == {
        "id": str(USER_ID),
        "username": user_row.username,
        "avatar_url": user_row.avatar_url,
    }

    session.get.assert_awaited_once_with(
        User,
        USER_ID,
    )


def test_auth_session_rejects_missing_user(
    session: Mock,
) -> None:
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            auth_api.auth_session(
                {"id": str(USER_ID)},
                session,
            )
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Authentication required"

    session.commit.assert_not_awaited()


def test_auth_session_accepts_missing_avatar(
    session: Mock,
    user_row: User,
) -> None:
    user_row.avatar_url = None
    session.get.return_value = user_row

    result = asyncio.run(
        auth_api.auth_session(
            {"id": str(USER_ID)},
            session,
        )
    )

    assert result["avatar_url"] is None


def test_auth_session_inactive_user_baseline(
    session: Mock,
    user_row: User,
) -> None:
    # Documents current behavior, not desired security behavior.
    user_row.is_active = False
    session.get.return_value = user_row

    result = asyncio.run(
        auth_api.auth_session(
            {"id": str(USER_ID)},
            session,
        )
    )

    assert result["id"] == str(USER_ID)


def test_github_login_requires_client_id(
    request_mock: Mock,
    settings: SimpleNamespace,
    redis: Mock,
) -> None:
    settings.github_oauth_client_id = ""

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth_api.github_login(request_mock, Response()))

    assert exc.value.status_code == 503
    assert exc.value.detail == ("GitHub OAuth is not configured")

    redis.set.assert_not_awaited()


def test_github_login_returns_authorization_url(
    request_mock: Mock,
    settings: SimpleNamespace,
    redis: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        auth_api,
        "generate_state",
        lambda: OAUTH_STATE,
    )

    response = Response()

    result = asyncio.run(auth_api.github_login(request_mock, response))

    parsed = urlparse(result.authorization_url)
    params = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "github.com"
    assert parsed.path == "/login/oauth/authorize"

    assert params == {
        "client_id": [settings.github_oauth_client_id],
        "redirect_uri": [settings.github_oauth_redirect_uri],
        "scope": ["read:user public_repo"],
        "state": [OAUTH_STATE],
    }

    assert result.state == OAUTH_STATE
    cookies = response_cookies(response)
    state_cookie = cookies[OAUTH_STATE_COOKIE]

    assert state_cookie.value == OAUTH_STATE
    assert state_cookie["httponly"]
    assert state_cookie["samesite"] == "lax"
    assert state_cookie["max-age"] == "600"
    assert state_cookie["path"] == "/"
    assert not state_cookie["secure"]

    assert response.headers["Cache-Control"] == "no-store"
    redis.set.assert_awaited_once_with(
        f"github-oauth:{OAUTH_STATE}",
        "1",
        ex=600,
        nx=True,
    )


def test_github_login_generates_unique_states(
    request_mock: Mock,
    redis: Mock,
) -> None:
    first = asyncio.run(auth_api.github_login(request_mock, Response()))

    second = asyncio.run(auth_api.github_login(request_mock, Response()))

    assert first.state != second.state
    assert redis.set.await_count == 2


@pytest.mark.parametrize(
    "state_value",
    [None, b"", "", False],
)
def test_callback_rejects_invalid_state(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
    oauth: SimpleNamespace,
    state_value: Any,
) -> None:
    redis.getdel.return_value = state_value

    with pytest.raises(HTTPException) as exc:
        invoke_callback(
            request_mock,
            session,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid or expired OAuth state")

    redis.delete.assert_not_awaited()
    oauth.exchange.assert_not_awaited()
    oauth.factory.assert_not_called()
    session.scalar.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "environment",
    ["development", "production"],
)
def test_callback_creates_user_and_session(
    request_mock: Mock,
    session: Mock,
    settings: SimpleNamespace,
    redis: Mock,
    oauth: SimpleNamespace,
    profile: dict[str, Any],
    environment: str,
) -> None:
    settings.app_env = environment

    response = invoke_callback(
        request_mock,
        session,
    )

    assert response.status_code == 302

    assert response.headers["location"] == ("http://localhost:3000/callback")

    redis.getdel.assert_awaited_once_with(f"github-oauth:{OAUTH_STATE}")

    redis.get.assert_not_awaited()
    redis.delete.assert_not_awaited()

    oauth.exchange.assert_awaited_once_with(
        OAUTH_CODE,
        settings.github_oauth_client_id,
        GITHUB_SECRET,
    )

    oauth.factory.assert_called_once_with(GITHUB_TOKEN)

    oauth.client.get_user.assert_awaited_once()

    assert session.add.call_count == 2

    created_user = session.add.call_args_list[0].args[0]
    stored_refresh = session.add.call_args_list[1].args[0]

    assert isinstance(created_user, User)
    assert isinstance(stored_refresh, RefreshToken)

    assert created_user.github_id == profile["id"]
    assert created_user.username == profile["login"]
    assert created_user.email == profile["email"]
    assert created_user.avatar_url == profile["avatar_url"]

    assert (
        auth.decrypt_secret(
            created_user.github_access_token_encrypted,
            TEST_SECRET,
        )
        == GITHUB_TOKEN
    )

    cookies = response_cookies(response)

    access_cookie = cookies["codeguard_access_token"]
    refresh_cookie = cookies["codeguard_refresh_token"]

    access_claims = auth.verify_jwt(
        access_cookie.value,
        TEST_SECRET,
    )

    refresh_claims = auth.verify_jwt(
        refresh_cookie.value,
        TEST_SECRET,
        "refresh",
    )

    assert access_claims["sub"] == str(created_user.id)
    assert refresh_claims["sub"] == str(created_user.id)

    assert stored_refresh.user_id == created_user.id

    assert stored_refresh.token_hash == (auth.refresh_token_hash(refresh_cookie.value))

    assert stored_refresh.expires_at > datetime.now(UTC)

    for cookie in (access_cookie, refresh_cookie):
        assert cookie["httponly"]
        assert cookie["samesite"] == "lax"
        assert cookie["path"] == "/"

        assert bool(cookie["secure"]) == (environment == "production")

    assert access_cookie["max-age"] == "1800"
    assert refresh_cookie["max-age"] == "2592000"

    # Baseline: the callback currently commits twice.
    assert session.commit.await_count == 2


def test_callback_updates_existing_user(
    request_mock: Mock,
    session: Mock,
    oauth: SimpleNamespace,
    user_row: User,
    profile: dict[str, Any],
) -> None:
    session.scalar.return_value = user_row

    profile["login"] = "updated-user"
    profile["email"] = None
    profile["avatar_url"] = None

    response = invoke_callback(
        request_mock,
        session,
    )

    assert response.status_code == 302

    assert user_row.id == USER_ID
    assert user_row.username == "updated-user"
    assert user_row.email is None
    assert user_row.avatar_url is None

    assert (
        auth.decrypt_secret(
            user_row.github_access_token_encrypted,
            TEST_SECRET,
        )
        == GITHUB_TOKEN
    )

    session.add.assert_called_once()

    stored = session.add.call_args.args[0]

    assert isinstance(stored, RefreshToken)
    assert stored.user_id == USER_ID
    assert session.commit.await_count == 2


def test_callback_accepts_missing_optional_profile_fields(
    request_mock: Mock,
    session: Mock,
    oauth: SimpleNamespace,
    profile: dict[str, Any],
) -> None:
    profile.pop("email")
    profile.pop("avatar_url")

    response = invoke_callback(
        request_mock,
        session,
    )

    assert response.status_code == 302

    created_user = session.add.call_args_list[0].args[0]

    assert created_user.email is None
    assert created_user.avatar_url is None


def test_callback_uses_first_allowed_origin(
    request_mock: Mock,
    session: Mock,
    settings: SimpleNamespace,
    oauth: SimpleNamespace,
) -> None:
    settings.allowed_origins = "https://frontend.example.com/,https://secondary.example.com"

    response = invoke_callback(
        request_mock,
        session,
    )

    assert response.headers["location"] == ("https://frontend.example.com/callback")


def test_callback_propagates_exchange_failure(
    request_mock: Mock,
    session: Mock,
    oauth: SimpleNamespace,
    redis: Mock,
) -> None:
    oauth.exchange.side_effect = HTTPException(
        status_code=400,
        detail="GitHub OAuth code was rejected",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_callback(
            request_mock,
            session,
        )

    assert exc.value.status_code == 400

    redis.getdel.assert_awaited_once()
    oauth.factory.assert_not_called()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_callback_propagates_profile_failure(
    request_mock: Mock,
    session: Mock,
    oauth: SimpleNamespace,
) -> None:
    oauth.client.get_user.side_effect = HTTPException(
        status_code=401,
        detail="GitHub authentication required",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_callback(
            request_mock,
            session,
        )

    assert exc.value.status_code == 401

    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_callback_consumes_state_before_exchange(
    request_mock: Mock,
    session: Mock,
    oauth: SimpleNamespace,
    redis: Mock,
) -> None:
    async def exchange(
        *args: Any,
        **kwargs: Any,
    ) -> str:
        redis.getdel.assert_awaited_once_with(f"github-oauth:{OAUTH_STATE}")

        return GITHUB_TOKEN

    oauth.exchange.side_effect = exchange

    response = invoke_callback(
        request_mock,
        session,
    )

    assert response.status_code == 302


def test_refresh_returns_new_access_token(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
) -> None:
    token = make_refresh_token()
    stored = make_stored_refresh(token)

    session.scalar.return_value = stored

    result = invoke_refresh(
        request_mock,
        session,
        token,
    )

    # Baseline: no replacement refresh token is returned.
    assert set(result) == {"access_token"}

    claims = auth.verify_jwt(
        result["access_token"],
        TEST_SECRET,
    )

    assert claims["sub"] == str(USER_ID)
    assert claims["type"] == "access"

    assert stored.revoked_at is not None

    redis.get.assert_awaited_once_with(f"auth:refresh:revoked:{auth.refresh_token_hash(token)}")

    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "token",
    ["", "invalid", "a.b.c"],
)
def test_refresh_rejects_invalid_token(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
    token: str,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            token,
        )

    assert exc.value.status_code == 401

    redis.get.assert_not_awaited()
    session.scalar.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_refresh_rejects_access_token(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            make_access_token(),
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token type"

    redis.get.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_refresh_rejects_expired_jwt(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
) -> None:
    token = auth.create_refresh_token(
        str(USER_ID),
        TEST_SECRET,
        days=-1,
    )

    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            token,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token expired"

    redis.get.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "marker",
    [b"1", "1", True],
)
def test_refresh_rejects_redis_revocation(
    request_mock: Mock,
    session: Mock,
    redis: Mock,
    marker: Any,
) -> None:
    redis.get.return_value = marker

    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            make_refresh_token(),
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Refresh token revoked"

    session.scalar.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_refresh_rejects_missing_database_token(
    request_mock: Mock,
    session: Mock,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            make_refresh_token(),
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Refresh token revoked"

    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    ("revoked", "expired"),
    [
        (True, False),
        (False, True),
        (True, True),
    ],
)
def test_refresh_rejects_invalid_stored_token(
    request_mock: Mock,
    session: Mock,
    revoked: bool,
    expired: bool,
) -> None:
    token = make_refresh_token()

    session.scalar.return_value = make_stored_refresh(
        token,
        revoked=revoked,
        expired=expired,
    )

    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            token,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Refresh token revoked"

    session.commit.assert_not_awaited()


def test_refresh_rejects_sequential_reuse(
    request_mock: Mock,
    session: Mock,
) -> None:
    token = make_refresh_token()

    session.scalar.return_value = make_stored_refresh(token)

    first = invoke_refresh(
        request_mock,
        session,
        token,
    )

    assert first["access_token"]

    with pytest.raises(HTTPException) as exc:
        invoke_refresh(
            request_mock,
            session,
            token,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Refresh token revoked"

    session.commit.assert_awaited_once()


def assert_logout_cookies_cleared(
    response: Response,
) -> None:
    cookies = response_cookies(response)

    for name in (
        "codeguard_access_token",
        "codeguard_refresh_token",
    ):
        assert cookies[name].value == ""
        assert cookies[name]["max-age"] == "0"
        assert cookies[name]["path"] == "/"


def test_logout_without_tokens(
    request_mock: Mock,
    redis: Mock,
) -> None:
    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_not_awaited()

    assert_logout_cookies_cleared(response)


def test_logout_revokes_body_refresh_token(
    request_mock: Mock,
    redis: Mock,
) -> None:
    token = make_refresh_token()

    result, response = invoke_logout(
        request_mock,
        token,
    )

    assert result == {"status": "logged_out"}

    redis.set.assert_awaited_once_with(
        f"auth:refresh:revoked:{auth.refresh_token_hash(token)}",
        "1",
        ex=30 * 24 * 60 * 60,
    )

    assert_logout_cookies_cleared(response)


def test_logout_revokes_cookie_refresh_token(
    request_mock: Mock,
    redis: Mock,
) -> None:
    token = make_refresh_token()

    request_mock.cookies["codeguard_refresh_token"] = token

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_awaited_once_with(
        f"auth:refresh:revoked:{auth.refresh_token_hash(token)}",
        "1",
        ex=2592000,
    )

    assert_logout_cookies_cleared(response)


def test_logout_prefers_body_refresh_token(
    request_mock: Mock,
    redis: Mock,
) -> None:
    body_token = make_refresh_token()
    cookie_token = make_refresh_token()

    request_mock.cookies["codeguard_refresh_token"] = cookie_token

    invoke_logout(
        request_mock,
        body_token,
    )

    redis.set.assert_awaited_once_with(
        f"auth:refresh:revoked:{auth.refresh_token_hash(body_token)}",
        "1",
        ex=2592000,
    )


def test_logout_revokes_access_cookie(
    request_mock: Mock,
    redis: Mock,
) -> None:
    token = make_access_token()

    request_mock.cookies["codeguard_access_token"] = token

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
    )

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_awaited_once_with(
        f"auth:access:revoked:{claims['jti']}",
        "1",
        ex=1800,
    )

    assert_logout_cookies_cleared(response)


def test_logout_revokes_both_tokens(
    request_mock: Mock,
    redis: Mock,
) -> None:
    access = make_access_token()
    refresh = make_refresh_token()

    request_mock.cookies = {
        "codeguard_access_token": access,
        "codeguard_refresh_token": refresh,
    }

    claims = auth.verify_jwt(
        access,
        TEST_SECRET,
    )

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    assert redis.set.await_count == 2

    redis.set.assert_any_await(
        f"auth:refresh:revoked:{auth.refresh_token_hash(refresh)}",
        "1",
        ex=2592000,
    )

    redis.set.assert_any_await(
        f"auth:access:revoked:{claims['jti']}",
        "1",
        ex=1800,
    )

    assert_logout_cookies_cleared(response)


@pytest.mark.parametrize(
    "token",
    ["invalid", "a.b.c"],
)
def test_logout_ignores_invalid_access_token(
    request_mock: Mock,
    redis: Mock,
    token: str,
) -> None:
    request_mock.cookies["codeguard_access_token"] = token

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_not_awaited()

    assert_logout_cookies_cleared(response)


def test_logout_ignores_expired_access_token(
    request_mock: Mock,
    redis: Mock,
) -> None:
    request_mock.cookies["codeguard_access_token"] = auth.create_access_token(
        str(USER_ID),
        TEST_SECRET,
        minutes=-1,
    )

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_not_awaited()

    assert_logout_cookies_cleared(response)


def test_logout_ignores_refresh_as_access(
    request_mock: Mock,
    redis: Mock,
) -> None:
    request_mock.cookies["codeguard_access_token"] = make_refresh_token()

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_not_awaited()

    assert_logout_cookies_cleared(response)


def test_logout_without_resources_baseline(
    request_mock: Mock,
    redis: Mock,
) -> None:
    # Documents current behavior only.
    # Server-side revocation is unavailable in this case.
    del request_mock.app.state.resources

    request_mock.cookies = {
        "codeguard_access_token": make_access_token(),
        "codeguard_refresh_token": make_refresh_token(),
    }

    result, response = invoke_logout(request_mock)

    assert result == {"status": "logged_out"}

    redis.set.assert_not_awaited()

    assert_logout_cookies_cleared(response)
