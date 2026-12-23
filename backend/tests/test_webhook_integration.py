from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from redis.asyncio import Redis

from app.api.v1 import webhooks
from app.core.config import get_settings
from app.services.webhooks import MAX_WEBHOOK_BODY_BYTES

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1",
)

TEST_SECRET = "synthetic-integration-webhook-secret"  # noqa: S105

WEBHOOK_PATH = "/api/v1/webhooks/github"


def make_payload(
    action: str = "opened",
    owner_type: str = "User",
) -> bytes:
    identifier = uuid.uuid4().hex

    data = {
        "action": action,
        "repository": {
            "id": 100,
            "full_name": "synthetic-owner/calculator",
            "owner": {
                "login": "synthetic-owner",
                "type": owner_type,
            },
        },
        "pull_request": {
            "id": 700,
            "number": 7,
            "title": f"Integration test {identifier}",
            "state": "open",
            "head": {
                "sha": "a" * 40,
                "ref": "feature/integration",
            },
            "base": {
                "sha": "b" * 40,
                "ref": "main",
            },
        },
    }

    return json.dumps(data).encode("utf-8")


def sign_payload(payload: bytes) -> str:
    digest = hmac.new(
        TEST_SECRET.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return f"sha256={digest}"


def make_headers(
    payload: bytes,
    event: str = "pull_request",
) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": str(uuid.uuid4()),
        "X-Hub-Signature-256": sign_payload(payload),
    }


def replay_key(payload: bytes) -> str:
    digest = hashlib.sha256(payload).hexdigest()

    return f"github:webhook:payload:{digest}"


@asynccontextmanager
async def integration_environment(
    *payloads: bytes,
) -> AsyncIterator[tuple[httpx.AsyncClient, Redis]]:
    settings = get_settings()

    redis = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=(settings.redis_password.get_secret_value() or None),
        socket_connect_timeout=(settings.infra_timeout_seconds),
        socket_timeout=(settings.infra_timeout_seconds),
    )

    keys = {replay_key(payload) for payload in payloads}

    try:
        assert await redis.ping()

        for key in keys:
            assert await redis.exists(key) == 0

        app = FastAPI()

        app.state.github_webhook_secret = TEST_SECRET

        app.state.resources = SimpleNamespace(
            redis=redis,
        )

        app.include_router(
            webhooks.router,
            prefix="/api/v1",
        )

        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            try:
                yield client, redis

            finally:
                if keys:
                    await redis.delete(*keys)

                    for key in keys:
                        assert await redis.exists(key) == 0

    finally:
        await redis.aclose()


@pytest.mark.parametrize(
    "action",
    ["opened", "synchronize", "reopened"],
)
def test_signed_webhook_acknowledges_without_execution(
    action: str,
) -> None:
    async def run() -> None:
        payload = make_payload(action)

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 200

            assert response.json() == {
                "status": "acknowledged",
                "reason": "automatic-review-disabled",
            }

            assert "review_id" not in response.json()

            key = replay_key(payload)

            assert await redis.get(key) == b"1"

            ttl = await redis.ttl(key)

            assert 0 < ttl <= 86400

    asyncio.run(run())


def test_webhook_rejects_missing_signature() -> None:
    async def run() -> None:
        payload = make_payload()
        headers = make_headers(payload)

        headers.pop("X-Hub-Signature-256")

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            assert response.status_code == 401

            assert response.json() == {
                "detail": "Invalid webhook signature",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


@pytest.mark.parametrize(
    "signature",
    [
        "sha256=" + "0" * 64,
        "sha1=" + "0" * 40,
        "sha256=invalid",
    ],
)
def test_webhook_rejects_invalid_signature(
    signature: str,
) -> None:
    async def run() -> None:
        payload = make_payload()
        headers = make_headers(payload)

        headers["X-Hub-Signature-256"] = signature

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            assert response.status_code == 401

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_tampered_payload() -> None:
    async def run() -> None:
        original = make_payload()
        modified = original + b" "

        headers = make_headers(original)

        async with integration_environment(
            original,
            modified,
        ) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=modified,
                headers=headers,
            )

            assert response.status_code == 401

            assert await redis.exists(replay_key(original)) == 0

            assert await redis.exists(replay_key(modified)) == 0

    asyncio.run(run())


@pytest.mark.parametrize(
    ("header", "detail"),
    [
        (
            "X-GitHub-Event",
            "Missing GitHub event",
        ),
        (
            "X-GitHub-Delivery",
            "Missing GitHub delivery ID",
        ),
    ],
)
def test_webhook_requires_headers(
    header: str,
    detail: str,
) -> None:
    async def run() -> None:
        payload = make_payload()
        headers = make_headers(payload)

        headers.pop(header)

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            assert response.status_code == 400

            assert response.json() == {
                "detail": detail,
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_invalid_delivery_header() -> None:
    async def run() -> None:
        payload = make_payload()
        headers = make_headers(payload)

        headers["X-GitHub-Delivery"] = "../invalid"

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            assert response.status_code == 400

            assert response.json() == {
                "detail": "Invalid GitHub delivery ID",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_signed_malformed_json() -> None:
    async def run() -> None:
        identifier = uuid.uuid4().hex

        payload = (f'{{"identifier":"{identifier}",').encode()

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 400

            assert response.json() == {
                "detail": "Invalid webhook JSON",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_signed_invalid_structure() -> None:
    async def run() -> None:
        payload = json.dumps([uuid.uuid4().hex]).encode("utf-8")

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 400

            assert response.json() == {
                "detail": "Invalid webhook payload",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_oversized_http_body() -> None:
    async def run() -> None:
        prefix = uuid.uuid4().hex.encode("ascii")

        payload = prefix + (b"x" * (MAX_WEBHOOK_BODY_BYTES - len(prefix) + 1))

        assert len(payload) == (MAX_WEBHOOK_BODY_BYTES + 1)

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 413

            assert response.json() == {
                "detail": "Webhook payload exceeds size limit",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_accepts_exact_body_size_limit() -> None:
    async def run() -> None:
        original = make_payload()

        payload = original + (b" " * (MAX_WEBHOOK_BODY_BYTES - len(original)))

        assert len(payload) == MAX_WEBHOOK_BODY_BYTES

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 200

            assert response.json()["status"] == ("acknowledged")

            assert await redis.exists(replay_key(payload)) == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    "event",
    ["ping", "push", "issues"],
)
def test_webhook_ignores_unsupported_events(
    event: str,
) -> None:
    async def run() -> None:
        payload = make_payload()

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(
                    payload,
                    event=event,
                ),
            )

            assert response.status_code == 200

            assert response.json() == {
                "status": "ignored",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_ignores_unsupported_pr_action() -> None:
    async def run() -> None:
        payload = make_payload(action="closed")

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 200

            assert response.json() == {
                "status": "ignored",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_ignores_organization_repository() -> None:
    async def run() -> None:
        payload = make_payload(
            owner_type="Organization",
        )

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 200

            assert response.json() == {
                "status": "ignored",
                "reason": "organization-repository",
            }

            assert await redis.exists(replay_key(payload)) == 0

    asyncio.run(run())


def test_webhook_rejects_repeated_delivery() -> None:
    async def run() -> None:
        payload = make_payload()
        headers = make_headers(payload)

        async with integration_environment(payload) as (client, redis):
            first = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            second = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=headers,
            )

            assert first.status_code == 200
            assert second.status_code == 200

            assert first.json()["status"] == ("acknowledged")

            assert second.json() == {
                "status": "duplicate",
            }

            assert await redis.exists(replay_key(payload)) == 1

    asyncio.run(run())


def test_webhook_rejects_replay_with_changed_delivery() -> None:
    async def run() -> None:
        payload = make_payload()

        first_headers = make_headers(payload)
        second_headers = make_headers(payload)

        assert first_headers["X-GitHub-Delivery"] != second_headers["X-GitHub-Delivery"]

        async with integration_environment(payload) as (client, redis):
            first = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=first_headers,
            )

            second = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=second_headers,
            )

            assert first.status_code == 200
            assert second.status_code == 200

            assert first.json()["status"] == ("acknowledged")

            assert second.json()["status"] == ("duplicate")

            assert await redis.exists(replay_key(payload)) == 1

    asyncio.run(run())


def test_webhook_accepts_distinct_signed_payloads() -> None:
    async def run() -> None:
        first_payload = make_payload("opened")
        second_payload = make_payload("synchronize")

        async with integration_environment(
            first_payload,
            second_payload,
        ) as (client, redis):
            first = await client.post(
                WEBHOOK_PATH,
                content=first_payload,
                headers=make_headers(first_payload),
            )

            second = await client.post(
                WEBHOOK_PATH,
                content=second_payload,
                headers=make_headers(second_payload),
            )

            assert first.status_code == 200
            assert second.status_code == 200

            assert first.json()["status"] == ("acknowledged")

            assert second.json()["status"] == ("acknowledged")

            assert (
                await redis.exists(
                    replay_key(first_payload),
                    replay_key(second_payload),
                )
                == 2
            )

    asyncio.run(run())


def test_webhook_atomic_concurrent_replay_protection() -> None:
    async def run() -> None:
        payload = make_payload()

        async with integration_environment(payload) as (client, redis):
            responses = await asyncio.gather(
                *[
                    client.post(
                        WEBHOOK_PATH,
                        content=payload,
                        headers=make_headers(payload),
                    )
                    for _ in range(20)
                ]
            )

            assert all(response.status_code == 200 for response in responses)

            results: list[dict[str, Any]] = [response.json() for response in responses]

            statuses = [result["status"] for result in results]

            assert statuses.count("acknowledged") == 1

            assert statuses.count("duplicate") == 19

            assert all("review_id" not in result for result in results)

            key = replay_key(payload)

            assert await redis.get(key) == b"1"

            ttl = await redis.ttl(key)

            assert 0 < ttl <= 86400

    asyncio.run(run())


def test_webhook_replay_key_cleanup() -> None:
    async def run() -> None:
        payload = make_payload()
        key = replay_key(payload)

        async with integration_environment(payload) as (client, redis):
            response = await client.post(
                WEBHOOK_PATH,
                content=payload,
                headers=make_headers(payload),
            )

            assert response.status_code == 200
            assert await redis.exists(key) == 1

        settings = get_settings()

        verification_redis = Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=(settings.redis_password.get_secret_value() or None),
            socket_connect_timeout=(settings.infra_timeout_seconds),
            socket_timeout=(settings.infra_timeout_seconds),
        )

        try:
            assert await verification_redis.exists(key) == 0

        finally:
            await verification_redis.aclose()

    asyncio.run(run())
