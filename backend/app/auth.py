import base64
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, Request


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(subject: str, secret: str, minutes: int = 30) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "sub": subject,
                "iat": int(datetime.now(UTC).timestamp()),
                "exp": int((datetime.now(UTC) + timedelta(minutes=minutes)).timestamp()),
                "jti": str(uuid.uuid4()),
                "type": "access",
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode()
    signature = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(signature)}"


def create_refresh_token(subject: str, secret: str, days: int = 30) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "sub": subject,
                "iat": int(datetime.now(UTC).timestamp()),
                "exp": int((datetime.now(UTC) + timedelta(days=days)).timestamp()),
                "jti": str(uuid.uuid4()),
                "type": "refresh",
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode()
    signature = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(signature)}"


def verify_jwt(token: str, secret: str, expected_type: str = "access") -> dict[str, Any]:
    try:
        header, payload, signature = token.split(".")
        signing_input = f"{header}.{payload}".encode()
        expected = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(_unb64(signature), expected):
            raise HTTPException(status_code=401, detail="Invalid token")
        claims = json.loads(_unb64(payload))
        if claims.get("type") != expected_type:
            raise HTTPException(status_code=401, detail="Invalid token type")
        if int(claims["exp"]) < datetime.now(UTC).timestamp():
            raise HTTPException(status_code=401, detail="Token expired")
        return cast(dict[str, Any], claims)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


def generate_state() -> str:
    return secrets.token_urlsafe(32)


def refresh_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def encrypt_secret(value: str, secret: str) -> str:
    key = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
    return key.encrypt(value.encode()).decode()


def decrypt_secret(value: str, secret: str) -> str:
    key = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
    try:
        return key.decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(status_code=401, detail="Stored credential is invalid") from exc


async def get_current_user(
    request: Request, authorization: str | None = Header(default=None)
) -> dict[str, str]:
    bearer = (
        authorization.removeprefix("Bearer ").strip()
        if authorization and authorization.startswith("Bearer ")
        else None
    )
    cookie = request.cookies.get("codeguard_access_token")
    token = bearer or cookie
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    from app.core.config import get_settings

    settings = get_settings()
    claims = verify_jwt(
        token,
        settings.jwt_secret.get_secret_value(),
    )
    jti = str(claims.get("jti", ""))
    resources = getattr(request.app.state, "resources", None)
    if jti and resources is not None:
        revoked = await resources.redis.get(f"auth:access:revoked:{jti}")
        if revoked:
            raise HTTPException(status_code=401, detail="Token revoked")
    return {"id": str(claims["sub"])}
