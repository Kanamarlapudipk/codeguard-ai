from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError

from app.api.v1 import webhooks

DELIVERY_ID = "synthetic-delivery-001"
HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40


def webhook_payload(
    action: str = "opened",
) -> dict[str, Any]:
    return {
        "action": action,
        "repository": {
            "id": 100,
            "full_name": "synthetic-owner/calculator",
            "owner": {
                "login": "synthetic-owner",
                "type": "User",
            },
        },
        "pull_request": {
            "id": 700,
            "number": 7,
            "title": "Handle division by zero",
            "state": "open",
            "head": {
                "sha": HEAD_SHA,
                "ref": "fix/calculator",
            },
            "base": {
                "sha": BASE_SHA,
                "ref": "main",
            },
        },
    }


def encode_payload(
    data: Any,
) -> bytes:
    return json.dumps(data).encode("utf-8")


@pytest.fixture
def redis() -> Mock:
    redis = Mock()
    redis.set = AsyncMock(return_value=True)
    redis.get = AsyncMock(return_value=None)
    redis.rpush = AsyncMock(return_value=1)
    redis.delete = AsyncMock(return_value=1)

    return redis


@pytest.fixture
def request_mock(redis: Mock) -> Mock:
    request = Mock()

    request.headers = {
        "X-GitHub-Event": "pull_request",
        "X-Github-Delivery": DELIVERY_ID,
    }

    request.app = SimpleNamespace(
        state=SimpleNamespace(
            resources=SimpleNamespace(
                redis=redis,
            )
        )
    )

    return request


@pytest.fixture
def verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncMock:
    verifier = AsyncMock(return_value=encode_payload(webhook_payload()))

    monkeypatch.setattr(
        webhooks,
        "require_verified_webhook",
        verifier,
    )

    return verifier


def invoke_webhook(
    request: Mock,
) -> dict[str, str]:
    return asyncio.run(webhooks.github_webhook(request))


def assert_no_queue_operations(
    redis: Mock,
) -> None:
    redis.rpush.assert_not_awaited()
    redis.get.assert_not_awaited()
    redis.delete.assert_not_awaited()


@pytest.mark.parametrize(
    "status_code",
    [400, 401, 413],
)
def test_webhook_propagates_verification_failure(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    status_code: int,
) -> None:
    verifier.side_effect = HTTPException(
        status_code=status_code,
        detail="Synthetic verification failure",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == status_code

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "delivery",
    [None, ""],
)
def test_webhook_requires_delivery_id(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    delivery: str | None,
) -> None:
    if delivery is None:
        request_mock.headers.pop("X-Github-Delivery")
    else:
        request_mock.headers["X-Github-Delivery"] = delivery

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Missing GitHub delivery ID")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "delivery",
    [
        " ",
        "delivery with spaces",
        "../delivery",
        "delivery:123",
        "delivery/123",
        "delivery\n123",
        "delivery\x00",
        "é" * 10,
        "a" * 129,
    ],
)
def test_webhook_rejects_invalid_delivery_id(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    delivery: str,
) -> None:
    request_mock.headers["X-Github-Delivery"] = delivery

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid GitHub delivery ID")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "delivery",
    [
        "a",
        "delivery_123",
        "delivery-123",
        "30000000-0000-4000-8000-000000000001",
        "a" * 128,
    ],
)
def test_webhook_accepts_valid_delivery_id(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    delivery: str,
) -> None:
    request_mock.headers["X-Github-Delivery"] = delivery

    result = invoke_webhook(request_mock)

    assert result["status"] == "acknowledged"

    redis.set.assert_awaited_once()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"{",
        b"invalid-json",
        b'{"action":}',
        b"\xff\xfe\xff",
    ],
)
def test_webhook_rejects_invalid_json(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    payload: bytes,
) -> None:
    verifier.return_value = payload

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == "Invalid webhook JSON"

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


def test_webhook_rejects_deeply_nested_array(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    verifier.return_value = b"[" * 2000 + b"]" * 2000

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400

    assert exc.value.detail in {
        "Invalid webhook JSON",
        "Invalid webhook payload",
    }

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


def test_webhook_handles_json_recursion_error(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decoder = Mock(side_effect=RecursionError("Synthetic JSON recursion failure"))

    monkeypatch.setattr(
        webhooks.json,
        "loads",
        decoder,
    )

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == "Invalid webhook JSON"

    decoder.assert_called_once()
    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "invalid",
        123,
        True,
        [1, 2, 3],
    ],
)
def test_webhook_requires_json_object(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    data: Any,
) -> None:
    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook payload")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "event",
    [
        "push",
        "ping",
        "issues",
        "release",
        "installation",
    ],
)
def test_webhook_ignores_unsupported_event(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    event: str,
) -> None:
    request_mock.headers["X-GitHub-Event"] = event

    verifier.return_value = b"{}"

    assert invoke_webhook(request_mock) == {
        "status": "ignored",
    }

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "action",
    [
        "closed",
        "edited",
        "assigned",
        "labeled",
        "ready_for_review",
    ],
)
def test_webhook_ignores_unsupported_action(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    action: str,
) -> None:
    verifier.return_value = encode_payload({"action": action})

    assert invoke_webhook(request_mock) == {
        "status": "ignored",
    }

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "action",
    [None, "", " ", 123, True, [], {}],
)
def test_webhook_rejects_invalid_action(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    action: Any,
) -> None:
    verifier.return_value = encode_payload({"action": action})

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook action")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "field",
    ["repository", "pull_request"],
)
@pytest.mark.parametrize(
    "value",
    [None, [], "invalid", 123, True],
)
def test_webhook_rejects_invalid_nested_object(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    field: str,
    value: Any,
) -> None:
    data = webhook_payload()
    data[field] = value

    verifier.return_value = encode_payload(data)

    expected = {
        "repository": "Invalid webhook repository",
        "pull_request": "Invalid webhook pull request",
    }

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == expected[field]

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    ("section", "field", "detail"),
    [
        (
            "repository",
            "id",
            "Invalid webhook repository ID",
        ),
        (
            "pull_request",
            "id",
            "Invalid webhook pull request ID",
        ),
        (
            "pull_request",
            "number",
            "Invalid webhook pull request number",
        ),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        0,
        -1,
        "100",
        100.5,
        [],
        {},
    ],
)
def test_webhook_rejects_invalid_integer_fields(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    section: str,
    field: str,
    detail: str,
    value: Any,
) -> None:
    data = webhook_payload()
    data[section][field] = value

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == detail

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "name",
    [
        None,
        123,
        [],
        "",
        "calculator",
        "/calculator",
        "synthetic-owner/",
        "owner/repo/extra",
        " /calculator",
        "owner/ ",
    ],
)
def test_webhook_rejects_invalid_repository_name(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    name: Any,
) -> None:
    data = webhook_payload()
    data["repository"]["full_name"] = name

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook repository name")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "owner",
    [
        None,
        [],
        "invalid",
        {},
        {"login": None, "type": "User"},
        {"login": "", "type": "User"},
        {"login": " ", "type": "User"},
        {"login": 123, "type": "User"},
        {"login": "synthetic-owner"},
        {
            "login": "synthetic-owner",
            "type": "",
        },
        {
            "login": "synthetic-owner",
            "type": 123,
        },
        {
            "login": "foreign-owner",
            "type": "User",
        },
    ],
)
def test_webhook_rejects_invalid_repository_owner(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    owner: Any,
) -> None:
    data = webhook_payload()
    data["repository"]["owner"] = owner

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook repository owner")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "owner_type",
    ["Organization", "organization", "Bot"],
)
def test_webhook_ignores_nonpersonal_repository(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    owner_type: str,
) -> None:
    data = webhook_payload()

    data["repository"]["owner"]["type"] = owner_type

    verifier.return_value = encode_payload(data)

    assert invoke_webhook(request_mock) == {
        "status": "ignored",
        "reason": "organization-repository",
    }

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "title",
    [None, "", " ", 123, [], {}],
)
def test_webhook_rejects_invalid_pr_title(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    title: Any,
) -> None:
    data = webhook_payload()
    data["pull_request"]["title"] = title

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook pull request title")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "state",
    [None, "", "closed", "merged", "OPEN", 123],
)
def test_webhook_rejects_invalid_pr_state(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    state: Any,
) -> None:
    data = webhook_payload()
    data["pull_request"]["state"] = state

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook pull request state")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "revision",
    ["head", "base"],
)
@pytest.mark.parametrize(
    "value",
    [None, [], "invalid", 123, {}],
)
def test_webhook_rejects_invalid_revision_object(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    revision: str,
    value: Any,
) -> None:
    data = webhook_payload()
    data["pull_request"][revision] = value

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook pull request revision")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "revision",
    ["head", "base"],
)
@pytest.mark.parametrize(
    "sha",
    [
        None,
        "",
        123,
        "a" * 39,
        "a" * 41,
        "g" * 40,
        "é" * 40,
    ],
)
def test_webhook_rejects_invalid_revision_sha(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    revision: str,
    sha: Any,
) -> None:
    data = webhook_payload()

    data["pull_request"][revision]["sha"] = sha

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook pull request revision")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "revision",
    ["head", "base"],
)
@pytest.mark.parametrize(
    "ref",
    [None, "", " ", 123, [], {}],
)
def test_webhook_rejects_invalid_revision_ref(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    revision: str,
    ref: Any,
) -> None:
    data = webhook_payload()

    data["pull_request"][revision]["ref"] = ref

    verifier.return_value = encode_payload(data)

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 400
    assert exc.value.detail == ("Invalid webhook pull request revision")

    redis.set.assert_not_awaited()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "action",
    ["opened", "synchronize", "reopened"],
)
def test_webhook_acknowledges_without_execution(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    action: str,
) -> None:
    payload = encode_payload(webhook_payload(action))

    verifier.return_value = payload

    result = invoke_webhook(request_mock)

    assert result == {
        "status": "acknowledged",
        "reason": "automatic-review-disabled",
    }

    digest = hashlib.sha256(payload).hexdigest()

    redis.set.assert_awaited_once_with(
        f"github:webhook:payload:{digest}",
        "1",
        ex=86400,
        nx=True,
    )

    assert "review_id" not in result

    assert_no_queue_operations(redis)


def test_webhook_accepts_case_insensitive_owner(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    data = webhook_payload()

    data["repository"]["owner"] = {
        "login": "SYNTHETIC-OWNER",
        "type": "uSeR",
    }

    data["pull_request"]["head"]["sha"] = HEAD_SHA.upper()

    verifier.return_value = encode_payload(data)

    assert invoke_webhook(request_mock)["status"] == "acknowledged"

    redis.set.assert_awaited_once()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "claim_result",
    [None, False],
)
def test_webhook_rejects_duplicate_payload(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    claim_result: Any,
) -> None:
    redis.set.return_value = claim_result

    assert invoke_webhook(request_mock) == {
        "status": "duplicate",
    }

    redis.set.assert_awaited_once()
    assert_no_queue_operations(redis)


@pytest.mark.parametrize(
    "error",
    [
        RedisError("Synthetic Redis failure"),
        OSError("Synthetic connection failure"),
    ],
)
def test_webhook_fails_closed_when_redis_unavailable(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
    error: Exception,
) -> None:
    redis.set.side_effect = error

    with pytest.raises(HTTPException) as exc:
        invoke_webhook(request_mock)

    assert exc.value.status_code == 503
    assert exc.value.detail == ("Webhook replay protection unavailable")

    assert_no_queue_operations(redis)


def test_webhook_replay_key_ignores_delivery_header(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    redis.set.side_effect = [True, None]

    first = invoke_webhook(request_mock)

    request_mock.headers["X-Github-Delivery"] = "different-delivery-id"

    second = invoke_webhook(request_mock)

    assert first["status"] == "acknowledged"
    assert second["status"] == "duplicate"

    calls = redis.set.await_args_list

    assert len(calls) == 2
    assert calls[0] == calls[1]

    assert_no_queue_operations(redis)


def test_webhook_distinct_payloads_use_distinct_keys(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    first = invoke_webhook(request_mock)

    data = webhook_payload("synchronize")

    data["pull_request"]["head"]["sha"] = "c" * 40

    verifier.return_value = encode_payload(data)

    second = invoke_webhook(request_mock)

    assert first["status"] == "acknowledged"
    assert second["status"] == "acknowledged"

    calls = redis.set.await_args_list

    assert len(calls) == 2

    assert calls[0].args[0] != calls[1].args[0]

    assert_no_queue_operations(redis)


def test_webhook_concurrent_duplicate_claims(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    claimed_keys: set[str] = set()

    async def atomic_set(
        key: str,
        value: str,
        *,
        ex: int,
        nx: bool,
    ) -> bool | None:
        assert value == "1"
        assert ex == 86400
        assert nx is True

        await asyncio.sleep(0)

        if key in claimed_keys:
            return None

        claimed_keys.add(key)

        return True

    redis.set.side_effect = atomic_set

    async def run_concurrently() -> list[dict[str, str]]:
        return await asyncio.gather(*[webhooks.github_webhook(request_mock) for _ in range(10)])

    results = asyncio.run(run_concurrently())

    statuses = [result["status"] for result in results]

    assert statuses.count("acknowledged") == 1
    assert statuses.count("duplicate") == 9

    assert len(claimed_keys) == 1
    assert redis.set.await_count == 10

    assert_no_queue_operations(redis)


def test_webhook_requires_no_database_resources(
    request_mock: Mock,
    redis: Mock,
    verifier: AsyncMock,
) -> None:
    resources = request_mock.app.state.resources

    assert not hasattr(resources, "sessions")
    assert not hasattr(resources, "engine")

    result = invoke_webhook(request_mock)

    assert result == {
        "status": "acknowledged",
        "reason": "automatic-review-disabled",
    }

    assert_no_queue_operations(redis)
