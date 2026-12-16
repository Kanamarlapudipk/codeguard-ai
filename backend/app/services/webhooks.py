from __future__ import annotations

import hashlib
import hmac

from fastapi import HTTPException, Request


def verify_github_signature(payload: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not secret:
        return False
    if not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


async def require_verified_webhook(request: Request) -> bytes:
    payload = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    event = request.headers.get("X-GitHub-Event")
    if not event:
        raise HTTPException(status_code=400, detail="Missing GitHub event")
    secret = getattr(request.app.state, "github_webhook_secret", "")
    if not secret or not verify_github_signature(payload, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    return payload
