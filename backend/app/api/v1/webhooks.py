from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from redis.exceptions import RedisError

from app.services.webhooks import require_verified_webhook

router = APIRouter(
    prefix="/webhooks",
    tags=["webhooks"],
)

WEBHOOK_REPLAY_TTL_SECONDS = 86400

SUPPORTED_PR_ACTIONS = frozenset({"opened", "synchronize", "reopened"})

DELIVERY_ID_PATTERN = re.compile(
    r"[A-Za-z0-9_-]{1,128}",
    flags=re.ASCII,
)

SHA_PATTERN = re.compile(
    r"[0-9a-fA-F]{40}",
    flags=re.ASCII,
)


def validate_delivery_id(delivery: str) -> None:
    if not delivery:
        raise HTTPException(
            status_code=400,
            detail="Missing GitHub delivery ID",
        )

    if DELIVERY_ID_PATTERN.fullmatch(delivery) is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid GitHub delivery ID",
        )


def parse_webhook_payload(
    payload: bytes,
) -> dict[str, Any]:
    try:
        data = json.loads(payload)

    except (ValueError, RecursionError) as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook JSON",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook payload",
        )

    return data


def is_positive_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_pr_payload(
    data: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    repository = data.get("repository")
    pull_request = data.get("pull_request")

    if not isinstance(repository, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository",
        )

    if not isinstance(pull_request, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook pull request",
        )

    if not is_positive_integer(repository.get("id")):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository ID",
        )

    full_name = repository.get("full_name")

    if not isinstance(full_name, str):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository name",
        )

    parts = full_name.split("/")

    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository name",
        )

    owner = repository.get("owner")

    if not isinstance(owner, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository owner",
        )

    login = owner.get("login")
    owner_type = owner.get("type")

    if (
        not isinstance(login, str)
        or not login.strip()
        or not is_nonempty_string(owner_type)
        or login.lower() != parts[0].lower()
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook repository owner",
        )

    if not is_positive_integer(pull_request.get("id")):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook pull request ID",
        )

    if not is_positive_integer(pull_request.get("number")):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook pull request number",
        )

    if not is_nonempty_string(pull_request.get("title")):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook pull request title",
        )

    if pull_request.get("state") != "open":
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook pull request state",
        )

    for revision_name in ("head", "base"):
        revision = pull_request.get(revision_name)

        if not isinstance(revision, dict):
            raise HTTPException(
                status_code=400,
                detail="Invalid webhook pull request revision",
            )

        sha = revision.get("sha")
        ref = revision.get("ref")

        if (
            not isinstance(sha, str)
            or SHA_PATTERN.fullmatch(sha) is None
            or not is_nonempty_string(ref)
        ):
            raise HTTPException(
                status_code=400,
                detail="Invalid webhook pull request revision",
            )

    return repository, pull_request


async def claim_webhook_delivery(
    request: Request,
    payload: bytes,
) -> bool:
    redis = request.app.state.resources.redis

    payload_digest = hashlib.sha256(
        payload,
    ).hexdigest()

    replay_key = f"github:webhook:payload:{payload_digest}"

    try:
        claimed = await redis.set(
            replay_key,
            "1",
            ex=WEBHOOK_REPLAY_TTL_SECONDS,
            nx=True,
        )

    except (RedisError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Webhook replay protection unavailable",
        ) from exc

    return bool(claimed)


@router.post("/github")
async def github_webhook(
    request: Request,
) -> dict[str, str]:
    payload = await require_verified_webhook(request)

    event = request.headers.get(
        "X-GitHub-Event",
        "",
    )

    delivery = request.headers.get(
        "X-Github-Delivery",
        "",
    )

    validate_delivery_id(delivery)

    data = parse_webhook_payload(payload)

    if event != "pull_request":
        return {"status": "ignored"}

    action = data.get("action")

    if not isinstance(action, str) or not action.strip():
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook action",
        )

    if action not in SUPPORTED_PR_ACTIONS:
        return {"status": "ignored"}

    repository, _ = validate_pr_payload(data)

    if repository["owner"]["type"].lower() != "user":
        return {
            "status": "ignored",
            "reason": "organization-repository",
        }

    if not await claim_webhook_delivery(
        request,
        payload,
    ):
        return {"status": "duplicate"}

    return {
        "status": "acknowledged",
        "reason": "automatic-review-disabled",
    }
