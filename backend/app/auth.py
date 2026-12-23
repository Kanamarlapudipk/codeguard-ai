from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any, TypeGuard

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, Request
from redis.exceptions import RedisError

MAX_JWT_LENGTH = 8192

JWT_HEADER = {
    "alg": "HS256",
    "typ": "JWT",
}

JWT_TYPES = frozenset({"access", "refresh"})

BASE64URL_PATTERN = re.compile(
    r"[A-Za-z0-9_-]*",
    flags=re.ASCII,
)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(value: str) -> bytes:
    if BASE64URL_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid Base64URL encoding")

    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )

    if _b64(decoded) != value:
        raise ValueError("Noncanonical Base64URL encoding")

    return decoded


def _is_valid_uuid(value: Any) -> bool:
    if not isinstance(value, str):
        return False

    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return False

    return str(parsed) == value and parsed.int != 0


def _is_valid_timestamp(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_valid_secret(secret: str) -> bool:
    return isinstance(secret, str) and bool(secret.strip())


def _reject_duplicate_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")

        result[key] = value

    return result


def _reject_json_constant(value: str) -> Any:
    raise ValueError("Invalid JSON constant")


def _decode_json_object(segment: str) -> dict[str, Any]:
    decoded = json.loads(
        _unb64(segment).decode("utf-8"),
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_json_constant,
    )

    if not isinstance(decoded, dict):
        raise ValueError("Invalid JWT JSON object")

    return decoded


def _create_token(
    subject: str,
    secret: str,
    token_type: str,
    lifetime_seconds: int,
) -> str:
    if not _is_valid_uuid(subject):
        raise ValueError("Invalid token subject")

    if not _is_valid_secret(secret):
        raise ValueError("Invalid signing secret")

    if token_type not in JWT_TYPES:
        raise ValueError("Invalid token type")

    now = int(datetime.now(UTC).timestamp())

    header = _b64(
        json.dumps(
            JWT_HEADER,
            separators=(",", ":"),
        ).encode()
    )

    payload = _b64(
        json.dumps(
            {
                "sub": subject,
                "iat": now,
                "exp": now + lifetime_seconds,
                "jti": str(uuid.uuid4()),
                "type": token_type,
            },
            separators=(",", ":"),
        ).encode()
    )

    signing_input = f"{header}.{payload}".encode()

    signature = hmac.new(
        secret.encode(),
        signing_input,
        hashlib.sha256,
    ).digest()

    return f"{header}.{payload}.{_b64(signature)}"


def create_access_token(
    subject: str,
    secret: str,
    minutes: int = 30,
) -> str:
    if not isinstance(minutes, int) or isinstance(minutes, bool):
        raise ValueError("Invalid access token lifetime")

    return _create_token(
        subject,
        secret,
        "access",
        minutes * 60,
    )


def create_refresh_token(
    subject: str,
    secret: str,
    days: int = 30,
) -> str:
    if not isinstance(days, int) or isinstance(days, bool):
        raise ValueError("Invalid refresh token lifetime")

    return _create_token(
        subject,
        secret,
        "refresh",
        days * 86400,
    )


def verify_jwt(
    token: str,
    secret: str,
    expected_type: str = "access",
) -> dict[str, Any]:
    try:
        if not _is_valid_secret(secret):
            raise ValueError("Invalid signing secret")

        if expected_type not in JWT_TYPES:
            raise ValueError("Invalid expected token type")

        if not isinstance(token, str) or not token or len(token) > MAX_JWT_LENGTH:
            raise ValueError("Invalid token length")

        header, payload, signature = token.split(".")

        if not header or not payload or not signature:
            raise ValueError("Missing JWT segment")

        signing_input = f"{header}.{payload}".encode()

        expected_signature = hmac.new(
            secret.encode(),
            signing_input,
            hashlib.sha256,
        ).digest()

        actual_signature = _unb64(signature)

        if not hmac.compare_digest(
            actual_signature,
            expected_signature,
        ):
            raise ValueError("Invalid token signature")

        decoded_header = _decode_json_object(header)

        if decoded_header != JWT_HEADER:
            raise ValueError("Invalid JWT header")

        claims = _decode_json_object(payload)

        if claims.get("type") != expected_type:
            raise HTTPException(
                status_code=401,
                detail="Invalid token type",
            )

        if not _is_valid_uuid(claims.get("sub")):
            raise ValueError("Invalid token subject")

        if not _is_valid_uuid(claims.get("jti")):
            raise ValueError("Invalid token identifier")

        issued_at = claims.get("iat")
        expires_at = claims.get("exp")

        if not _is_valid_timestamp(issued_at):
            raise ValueError("Invalid issued-at timestamp")

        if not _is_valid_timestamp(expires_at):
            raise ValueError("Invalid expiration timestamp")

        now = int(datetime.now(UTC).timestamp())

        if expires_at <= now:
            raise HTTPException(
                status_code=401,
                detail="Token expired",
            )

        if issued_at > now:
            raise ValueError("Token issued in the future")

        return claims

    except HTTPException:
        raise

    except (
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid token",
        ) from exc


def generate_state() -> str:
    return secrets.token_urlsafe(32)


def refresh_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def encrypt_secret(value: str, secret: str) -> str:
    if not _is_valid_secret(secret):
        raise ValueError("Invalid encryption secret")

    key = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))

    return key.encrypt(value.encode()).decode()


def decrypt_secret(value: str, secret: str) -> str:
    try:
        if not _is_valid_secret(secret):
            raise ValueError("Invalid encryption secret")

        key = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))

        return key.decrypt(value.encode()).decode()

    except (
        InvalidToken,
        ValueError,
        TypeError,
    ) as exc:
        raise HTTPException(
            status_code=401,
            detail="Stored credential is invalid",
        ) from exc


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    bearer = (
        authorization.removeprefix("Bearer ").strip()
        if authorization and authorization.startswith("Bearer ")
        else None
    )

    cookie = request.cookies.get("codeguard_access_token")

    token = bearer or cookie

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
        )

    from app.core.config import get_settings

    settings = get_settings()

    claims = verify_jwt(
        token,
        settings.jwt_secret.get_secret_value(),
    )

    resources = getattr(
        request.app.state,
        "resources",
        None,
    )

    redis = getattr(resources, "redis", None)

    if redis is None:
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable",
        )

    jti = claims["jti"]

    try:
        revoked = await redis.get(f"auth:access:revoked:{jti}")

    except (RedisError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable",
        ) from exc

    if revoked is not None:
        raise HTTPException(
            status_code=401,
            detail="Token revoked",
        )

    return {"id": str(claims["sub"])}
