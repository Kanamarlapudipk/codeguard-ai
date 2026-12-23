from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from redis.exceptions import RedisError

from app import auth
from app.core import config

TEST_SECRET = "synthetic-auth-test-secret"  # noqa: S105
OTHER_SECRET = "synthetic-other-test-secret"  # noqa: S105
USER_ID = "10000000-0000-4000-8000-000000000001"


@pytest.fixture
def redis() -> Mock:
    redis = Mock()
    redis.get = AsyncMock(return_value=None)
    return redis


@pytest.fixture
def request_mock(redis: Mock) -> Mock:
    request = Mock()
    request.cookies = {}

    request.app = SimpleNamespace(
        state=SimpleNamespace(
            resources=SimpleNamespace(
                redis=redis,
            )
        )
    )

    return request


@pytest.fixture
def settings(
    monkeypatch: pytest.MonkeyPatch,
) -> SimpleNamespace:
    settings = SimpleNamespace(
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_access_minutes=30,
        jwt_refresh_days=30,
    )

    monkeypatch.setattr(
        config,
        "get_settings",
        lambda: settings,
    )

    return settings


def access_token() -> str:
    return auth.create_access_token(
        USER_ID,
        TEST_SECRET,
    )


def refresh_token() -> str:
    return auth.create_refresh_token(
        USER_ID,
        TEST_SECRET,
    )


def decode_segment(
    segment: str,
) -> dict[str, Any]:
    padding = "=" * (-len(segment) % 4)

    decoded = base64.urlsafe_b64decode(segment + padding)

    return json.loads(decoded)


def invoke_current_user(
    request: Mock,
    authorization: str | None = None,
) -> dict[str, str]:
    return asyncio.run(
        auth.get_current_user(
            request,
            authorization,
        )
    )


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"a",
        b"ab",
        b"abc",
        b"hello world",
        bytes(range(256)),
        b"Unicode test",
    ],
)
def test_base64_round_trip(
    data: bytes,
) -> None:
    encoded = auth._b64(data)

    assert "=" not in encoded
    assert auth._unb64(encoded) == data


@pytest.mark.parametrize(
    "minutes",
    [1, 5, 15, 30, 60],
)
def test_create_access_token(
    minutes: int,
) -> None:
    token = auth.create_access_token(
        USER_ID,
        TEST_SECRET,
        minutes,
    )

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
    )

    assert claims["sub"] == USER_ID
    assert claims["type"] == "access"

    assert claims["exp"] - claims["iat"] == minutes * 60

    assert uuid.UUID(claims["jti"])


@pytest.mark.parametrize(
    "days",
    [1, 7, 14, 30, 90],
)
def test_create_refresh_token(
    days: int,
) -> None:
    token = auth.create_refresh_token(
        USER_ID,
        TEST_SECRET,
        days,
    )

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
        "refresh",
    )

    assert claims["sub"] == USER_ID
    assert claims["type"] == "refresh"

    assert claims["exp"] - claims["iat"] == days * 86400

    assert uuid.UUID(claims["jti"])


@pytest.mark.parametrize(
    "factory",
    [
        auth.create_access_token,
        auth.create_refresh_token,
    ],
)
def test_jwt_has_expected_header(
    factory: Any,
) -> None:
    token = factory(
        USER_ID,
        TEST_SECRET,
    )

    header, payload, signature = token.split(".")

    assert decode_segment(header) == {
        "alg": "HS256",
        "typ": "JWT",
    }

    assert payload
    assert signature


@pytest.mark.parametrize(
    "factory",
    [
        auth.create_access_token,
        auth.create_refresh_token,
    ],
)
def test_generated_tokens_are_unique(
    factory: Any,
) -> None:
    tokens = {factory(USER_ID, TEST_SECRET) for _ in range(20)}

    assert len(tokens) == 20


@pytest.mark.parametrize(
    "token",
    [
        "",
        "invalid",
        "one.two",
        "one.two.three.four",
        "...",
        "a.b.c",
        "invalid.invalid.invalid",
        "a..c",
        "a.b.",
    ],
)
def test_verify_jwt_rejects_malformed_token(
    token: str,
) -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            token,
            TEST_SECRET,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"


def test_verify_jwt_rejects_wrong_secret() -> None:
    token = access_token()

    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            token,
            OTHER_SECRET,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"


@pytest.mark.parametrize(
    "segment_index",
    [0, 1, 2],
)
def test_verify_jwt_rejects_tampered_segment(
    segment_index: int,
) -> None:
    parts = access_token().split(".")

    original = parts[segment_index]

    replacement = "B" if original[0] == "A" else "A"

    parts[segment_index] = replacement + original[1:]

    tampered = ".".join(parts)

    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            tampered,
            TEST_SECRET,
        )

    assert exc.value.status_code == 401


def test_verify_jwt_rejects_refresh_as_access() -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            refresh_token(),
            TEST_SECRET,
            "access",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token type"


def test_verify_jwt_rejects_access_as_refresh() -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            access_token(),
            TEST_SECRET,
            "refresh",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token type"


def test_verify_jwt_rejects_expired_access_token() -> None:
    token = auth.create_access_token(
        USER_ID,
        TEST_SECRET,
        minutes=-1,
    )

    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            token,
            TEST_SECRET,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token expired"


def test_verify_jwt_rejects_expired_refresh_token() -> None:
    token = auth.create_refresh_token(
        USER_ID,
        TEST_SECRET,
        days=-1,
    )

    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            token,
            TEST_SECRET,
            "refresh",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token expired"


def test_generate_state_is_nonempty() -> None:
    state = auth.generate_state()

    assert isinstance(state, str)
    assert len(state) >= 32


def test_generate_state_is_unique() -> None:
    states = {auth.generate_state() for _ in range(100)}

    assert len(states) == 100


def test_generate_state_is_url_safe() -> None:
    state = auth.generate_state()

    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"

    assert all(character in allowed for character in state)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "synthetic-token",
        "another-token",
        "Unicode-token-\u03a9",
    ],
)
def test_refresh_token_hash(
    value: str,
) -> None:
    expected = hashlib.sha256(value.encode()).hexdigest()

    result = auth.refresh_token_hash(value)

    assert result == expected
    assert len(result) == 64


def test_refresh_token_hash_is_deterministic() -> None:
    token = refresh_token()

    assert auth.refresh_token_hash(token) == auth.refresh_token_hash(token)


def test_distinct_refresh_tokens_have_distinct_hashes() -> None:
    first = refresh_token()
    second = refresh_token()

    assert first != second

    assert auth.refresh_token_hash(first) != auth.refresh_token_hash(second)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "synthetic-github-token",
        "text with spaces",
        "Unicode-\u03a9-\u4e2d",
        "a" * 4096,
    ],
)
def test_credential_encryption_round_trip(
    value: str,
) -> None:
    encrypted = auth.encrypt_secret(
        value,
        TEST_SECRET,
    )

    assert encrypted != value

    assert (
        auth.decrypt_secret(
            encrypted,
            TEST_SECRET,
        )
        == value
    )


def test_credential_encryption_is_randomized() -> None:
    value = "synthetic-credential"

    first = auth.encrypt_secret(
        value,
        TEST_SECRET,
    )

    second = auth.encrypt_secret(
        value,
        TEST_SECRET,
    )

    assert first != second

    assert (
        auth.decrypt_secret(
            first,
            TEST_SECRET,
        )
        == value
    )

    assert (
        auth.decrypt_secret(
            second,
            TEST_SECRET,
        )
        == value
    )


def test_decrypt_rejects_wrong_secret() -> None:
    encrypted = auth.encrypt_secret(
        "synthetic-credential",
        TEST_SECRET,
    )

    with pytest.raises(HTTPException) as exc:
        auth.decrypt_secret(
            encrypted,
            OTHER_SECRET,
        )

    assert exc.value.status_code == 401

    assert exc.value.detail == ("Stored credential is invalid")


@pytest.mark.parametrize(
    "value",
    [
        "",
        "invalid",
        "not-encrypted",
        "!!!",
        "a" * 100,
    ],
)
def test_decrypt_rejects_invalid_ciphertext(
    value: str,
) -> None:
    with pytest.raises(HTTPException) as exc:
        auth.decrypt_secret(
            value,
            TEST_SECRET,
        )

    assert exc.value.status_code == 401

    assert exc.value.detail == ("Stored credential is invalid")


def test_decrypt_rejects_tampered_ciphertext() -> None:
    encrypted = auth.encrypt_secret(
        "synthetic-credential",
        TEST_SECRET,
    )

    replacement = "B" if encrypted[0] == "A" else "A"

    tampered = replacement + encrypted[1:]

    with pytest.raises(HTTPException) as exc:
        auth.decrypt_secret(
            tampered,
            TEST_SECRET,
        )

    assert exc.value.status_code == 401


def test_current_user_accepts_bearer_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    token = access_token()

    result = invoke_current_user(
        request_mock,
        f"Bearer {token}",
    )

    assert result == {
        "id": USER_ID,
    }

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
    )

    redis.get.assert_awaited_once_with(f"auth:access:revoked:{claims['jti']}")


def test_current_user_accepts_cookie(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    token = access_token()

    request_mock.cookies["codeguard_access_token"] = token

    assert invoke_current_user(request_mock) == {
        "id": USER_ID,
    }

    redis.get.assert_awaited_once()


def test_current_user_prefers_bearer_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    other_user_id = str(uuid.uuid4())

    request_mock.cookies["codeguard_access_token"] = auth.create_access_token(
        other_user_id,
        TEST_SECRET,
    )

    result = invoke_current_user(
        request_mock,
        f"Bearer {access_token()}",
    )

    assert result == {
        "id": USER_ID,
    }

    redis.get.assert_awaited_once()


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "",
        "Basic credentials",
        "Bearer ",
        "bearer invalid",
    ],
)
def test_current_user_requires_authentication(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
    authorization: str | None,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            authorization,
        )

    assert exc.value.status_code == 401

    assert exc.value.detail == ("Authentication required")

    redis.get.assert_not_awaited()


def test_current_user_rejects_invalid_bearer_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            "Bearer invalid-token",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"

    redis.get.assert_not_awaited()


def test_current_user_rejects_invalid_cookie(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    request_mock.cookies["codeguard_access_token"] = "invalid-token"  # noqa: S105

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(request_mock)

    assert exc.value.status_code == 401

    redis.get.assert_not_awaited()


def test_current_user_rejects_refresh_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {refresh_token()}",
        )

    assert exc.value.status_code == 401

    assert exc.value.detail == ("Invalid token type")

    redis.get.assert_not_awaited()


def test_current_user_rejects_expired_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    token = auth.create_access_token(
        USER_ID,
        TEST_SECRET,
        minutes=-1,
    )

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {token}",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token expired"

    redis.get.assert_not_awaited()


@pytest.mark.parametrize(
    "revocation_value",
    [b"1", "1", True],
)
def test_current_user_rejects_revoked_token(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
    revocation_value: Any,
) -> None:
    redis.get.return_value = revocation_value

    token = access_token()

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {token}",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token revoked"

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
    )

    redis.get.assert_awaited_once_with(f"auth:access:revoked:{claims['jti']}")


def test_current_user_rejects_missing_resources(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
) -> None:
    del request_mock.app.state.resources

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {access_token()}",
        )

    assert exc.value.status_code == 503

    assert exc.value.detail == ("Authentication service unavailable")

    redis.get.assert_not_awaited()


def valid_security_claims() -> dict[str, Any]:
    now = int(datetime.now(UTC).timestamp())

    return {
        "sub": USER_ID,
        "iat": now - 10,
        "exp": now + 1800,
        "jti": str(uuid.uuid4()),
        "type": "access",
    }


def sign_raw_jwt(
    header: bytes,
    payload: bytes,
    secret: str = TEST_SECRET,
) -> str:
    encoded_header = auth._b64(header)
    encoded_payload = auth._b64(payload)

    signing_input = f"{encoded_header}.{encoded_payload}"

    signature = hmac.new(
        secret.encode(),
        signing_input.encode(),
        hashlib.sha256,
    ).digest()

    return f"{signing_input}.{auth._b64(signature)}"


def sign_security_claims(
    claims: dict[str, Any],
    header: dict[str, Any] | None = None,
) -> str:
    if header is None:
        header = {
            "alg": "HS256",
            "typ": "JWT",
        }

    return sign_raw_jwt(
        json.dumps(header).encode(),
        json.dumps(claims).encode(),
    )


def assert_invalid_security_token(
    token: str,
    detail: str = "Invalid token",
) -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(token, TEST_SECRET)

    assert exc.value.status_code == 401
    assert exc.value.detail == detail


@pytest.mark.parametrize(
    "value",
    [
        "!",
        "a+b",
        "a/b",
        "YQ==",
        "YQ=",
        "Y Q",
        "YQ\n",
        "YQ\r",
        "\u03a9",
        "a",
        "YR",
    ],
)
def test_strict_base64url_rejects_invalid_encoding(
    value: str,
) -> None:
    with pytest.raises(ValueError):
        auth._unb64(value)


@pytest.mark.parametrize(
    "header",
    [
        {},
        {"alg": "none", "typ": "JWT"},
        {"alg": "HS512", "typ": "JWT"},
        {"alg": "RS256", "typ": "JWT"},
        {"alg": "hs256", "typ": "JWT"},
        {"alg": "HS256"},
        {"typ": "JWT"},
        {"alg": "HS256", "typ": "jwt"},
        {"alg": "HS256", "typ": None},
        {"alg": None, "typ": "JWT"},
        {"alg": "HS256", "typ": "JWT", "kid": "unknown"},
        {"alg": "HS256", "typ": "JWT", "crit": ["custom"]},
    ],
)
def test_strict_jwt_rejects_invalid_header(
    header: dict[str, Any],
) -> None:
    token = sign_security_claims(
        valid_security_claims(),
        header,
    )

    assert_invalid_security_token(token)


@pytest.mark.parametrize(
    "header",
    [
        b"null",
        b"[]",
        b"123",
        b"true",
        b'"JWT"',
        b"{",
        b"\xff",
        b'{"alg":"none","alg":"HS256","typ":"JWT"}',
        b'{"alg":"HS256","typ":"JWT","x":NaN}',
        b'{"alg":"HS256","typ":"JWT","x":Infinity}',
    ],
)
def test_strict_jwt_rejects_invalid_header_json(
    header: bytes,
) -> None:
    token = sign_raw_jwt(
        header,
        json.dumps(valid_security_claims()).encode(),
    )

    assert_invalid_security_token(token)


@pytest.mark.parametrize(
    "payload",
    [
        b"null",
        b"[]",
        b"123",
        b"true",
        b'"claims"',
        b"{",
        b"\xff",
        b'{"sub":"first","sub":"second"}',
        b'{"exp":NaN}',
        b'{"exp":Infinity}',
        b'{"exp":-Infinity}',
    ],
)
def test_strict_jwt_rejects_invalid_payload_json(
    payload: bytes,
) -> None:
    token = sign_raw_jwt(
        b'{"alg":"HS256","typ":"JWT"}',
        payload,
    )

    assert_invalid_security_token(token)


@pytest.mark.parametrize(
    "claim",
    ["sub", "jti", "iat", "exp", "type"],
)
def test_strict_jwt_requires_all_claims(
    claim: str,
) -> None:
    claims = valid_security_claims()

    del claims[claim]

    expected_detail = "Invalid token type" if claim == "type" else "Invalid token"

    assert_invalid_security_token(
        sign_security_claims(claims),
        expected_detail,
    )


@pytest.mark.parametrize("claim", ["sub", "jti"])
@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        123,
        [],
        {},
        "",
        " ",
        "user-1",
        "not-a-uuid",
        "00000000-0000-0000-0000-000000000000",
        "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA",
        "10000000000040008000000000000001",
        "{10000000-0000-4000-8000-000000000001}",
        " 10000000-0000-4000-8000-000000000001",
    ],
)
def test_strict_jwt_rejects_invalid_uuid_claims(
    claim: str,
    value: Any,
) -> None:
    claims = valid_security_claims()

    claims[claim] = value

    assert_invalid_security_token(sign_security_claims(claims))


@pytest.mark.parametrize("claim", ["iat", "exp"])
@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        "",
        "1234567890",
        1234567890.5,
        0,
        -1,
        [],
        {},
    ],
)
def test_strict_jwt_rejects_invalid_timestamps(
    claim: str,
    value: Any,
) -> None:
    claims = valid_security_claims()

    claims[claim] = value

    assert_invalid_security_token(sign_security_claims(claims))


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "ACCESS",
        "refresh",
        "unknown",
        1,
        True,
        [],
        {},
    ],
)
def test_strict_jwt_rejects_invalid_token_type(
    value: Any,
) -> None:
    claims = valid_security_claims()

    claims["type"] = value

    assert_invalid_security_token(
        sign_security_claims(claims),
        "Invalid token type",
    )


def test_strict_jwt_rejects_future_issued_at() -> None:
    claims = valid_security_claims()

    now = int(datetime.now(UTC).timestamp())

    claims["iat"] = now + 600
    claims["exp"] = now + 1800

    assert_invalid_security_token(sign_security_claims(claims))


def test_strict_jwt_rejects_expired_timestamp() -> None:
    claims = valid_security_claims()

    now = int(datetime.now(UTC).timestamp())

    claims["iat"] = now - 120
    claims["exp"] = now - 60

    assert_invalid_security_token(
        sign_security_claims(claims),
        "Token expired",
    )


def test_strict_jwt_rejects_expiration_at_current_time() -> None:
    claims = valid_security_claims()

    claims["exp"] = int(datetime.now(UTC).timestamp())

    assert_invalid_security_token(
        sign_security_claims(claims),
        "Token expired",
    )


def test_strict_jwt_accepts_valid_signed_claims() -> None:
    claims = valid_security_claims()

    token = sign_security_claims(claims)

    assert (
        auth.verify_jwt(
            token,
            TEST_SECRET,
        )
        == claims
    )


def test_strict_jwt_rejects_oversized_signed_token() -> None:
    claims = valid_security_claims()

    claims["padding"] = "x" * auth.MAX_JWT_LENGTH

    token = sign_security_claims(claims)

    assert len(token) > auth.MAX_JWT_LENGTH

    assert_invalid_security_token(token)


@pytest.mark.parametrize(
    "token",
    [
        None,
        True,
        False,
        123,
        [],
        {},
        b"invalid",
    ],
)
def test_strict_jwt_rejects_non_string_token(
    token: Any,
) -> None:
    assert_invalid_security_token(token)


@pytest.mark.parametrize(
    "secret",
    [
        "",
        " ",
        "\t",
        "\n",
        None,
        True,
        123,
    ],
)
def test_strict_jwt_rejects_invalid_signing_secret(
    secret: Any,
) -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            access_token(),
            secret,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"


@pytest.mark.parametrize(
    "expected_type",
    [
        "",
        "unknown",
        "ACCESS",
        None,
        True,
        [],
        {},
    ],
)
def test_strict_jwt_rejects_invalid_expected_type(
    expected_type: Any,
) -> None:
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(
            access_token(),
            TEST_SECRET,
            expected_type,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"


@pytest.mark.parametrize(
    "factory",
    [
        auth.create_access_token,
        auth.create_refresh_token,
    ],
)
@pytest.mark.parametrize(
    "subject",
    [
        None,
        "",
        " ",
        "user-1",
        123,
        True,
        "00000000-0000-0000-0000-000000000000",
    ],
)
def test_token_creation_rejects_invalid_subject(
    factory: Any,
    subject: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid token subject",
    ):
        factory(subject, TEST_SECRET)


@pytest.mark.parametrize(
    "factory",
    [
        auth.create_access_token,
        auth.create_refresh_token,
    ],
)
@pytest.mark.parametrize(
    "secret",
    ["", " ", None, True, 123],
)
def test_token_creation_rejects_invalid_secret(
    factory: Any,
    secret: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid signing secret",
    ):
        factory(USER_ID, secret)


@pytest.mark.parametrize(
    "factory",
    [
        auth.create_access_token,
        auth.create_refresh_token,
    ],
)
@pytest.mark.parametrize(
    "lifetime",
    [
        None,
        True,
        False,
        "30",
        30.5,
        [],
        {},
    ],
)
def test_token_creation_rejects_invalid_lifetime_type(
    factory: Any,
    lifetime: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid .* token lifetime",
    ):
        factory(
            USER_ID,
            TEST_SECRET,
            lifetime,
        )


def test_internal_token_creation_rejects_invalid_type() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid token type",
    ):
        auth._create_token(
            USER_ID,
            TEST_SECRET,
            "unknown",
            1800,
        )


@pytest.mark.parametrize(
    "secret",
    ["", " ", "\n", None, True, 123],
)
def test_encryption_rejects_invalid_secret(
    secret: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid encryption secret",
    ):
        auth.encrypt_secret(
            "synthetic-credential",
            secret,
        )


@pytest.mark.parametrize(
    "secret",
    ["", " ", "\n", None, True, 123],
)
def test_decryption_rejects_invalid_secret(
    secret: Any,
) -> None:
    encrypted = auth.encrypt_secret(
        "synthetic-credential",
        TEST_SECRET,
    )

    with pytest.raises(HTTPException) as exc:
        auth.decrypt_secret(
            encrypted,
            secret,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == ("Stored credential is invalid")


@pytest.mark.parametrize(
    "error",
    [
        RedisError("synthetic Redis failure"),
        OSError("synthetic network failure"),
        TimeoutError("synthetic timeout"),
    ],
)
def test_current_user_fails_closed_on_redis_error(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
    error: Exception,
) -> None:
    redis.get.side_effect = error

    token = access_token()

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {token}",
        )

    assert exc.value.status_code == 503

    assert exc.value.detail == ("Authentication service unavailable")

    claims = auth.verify_jwt(
        token,
        TEST_SECRET,
    )

    redis.get.assert_awaited_once_with(f"auth:access:revoked:{claims['jti']}")


@pytest.mark.parametrize(
    "resources",
    [
        None,
        SimpleNamespace(),
        SimpleNamespace(redis=None),
    ],
)
def test_current_user_rejects_unavailable_redis(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
    resources: Any,
) -> None:
    request_mock.app.state.resources = resources

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {access_token()}",
        )

    assert exc.value.status_code == 503

    assert exc.value.detail == ("Authentication service unavailable")

    redis.get.assert_not_awaited()


@pytest.mark.parametrize(
    "revocation_value",
    [b"", "", False, 0, b"0"],
)
def test_current_user_rejects_any_revocation_marker(
    request_mock: Mock,
    redis: Mock,
    settings: SimpleNamespace,
    revocation_value: Any,
) -> None:
    redis.get.return_value = revocation_value

    with pytest.raises(HTTPException) as exc:
        invoke_current_user(
            request_mock,
            f"Bearer {access_token()}",
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Token revoked"

    redis.get.assert_awaited_once()
