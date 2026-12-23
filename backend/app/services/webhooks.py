from __future__ import annotations

import hashlib
import hmac
import re

from fastapi import HTTPException, Request

MAX_WEBHOOK_BODY_BYTES = 2 * 1024 * 1024

GITHUB_SIGNATURE_PATTERN = re.compile(
    r"sha256=[0-9a-f]{64}",
    flags=re.ASCII,
)


def verify_github_signature(
    payload: bytes,
    signature: str | None,
    secret: str,
) -> bool:
    if not isinstance(signature, str) or not signature:
        return False

    if not isinstance(secret, str) or not secret.strip():
        return False

    if GITHUB_SIGNATURE_PATTERN.fullmatch(signature) is None:
        return False

    expected = (
        "sha256="
        + hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
    )

    return hmac.compare_digest(
        expected,
        signature,
    )


async def read_webhook_body(
    request: Request,
) -> bytes:
    body = bytearray()

    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BODY_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Webhook payload exceeds size limit",
            )

        body.extend(chunk)

    return bytes(body)


async def require_verified_webhook(
    request: Request,
) -> bytes:
    event = request.headers.get(
        "X-GitHub-Event",
    )

    if not event or not event.strip():
        raise HTTPException(
            status_code=400,
            detail="Missing GitHub event",
        )

    signature = request.headers.get(
        "X-Hub-Signature-256",
    )

    secret = getattr(
        request.app.state,
        "github_webhook_secret",
        "",
    )

    if not isinstance(secret, str) or not secret.strip():
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

    if not isinstance(signature, str) or GITHUB_SIGNATURE_PATTERN.fullmatch(signature) is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

    payload = await read_webhook_body(request)

    if not verify_github_signature(
        payload,
        signature,
        secret,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

    return payload
