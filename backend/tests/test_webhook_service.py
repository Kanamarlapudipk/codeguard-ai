from __future__ import annotations

import asyncio
import hashlib
import hmac
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.services import webhooks

SECRET = "synthetic-webhook-secret"  # noqa: S105
PAYLOAD = b'{"action":"opened","number":7}'
EVENT = "pull_request"


def sign_payload(
    payload: bytes = PAYLOAD,
    secret: str = SECRET,
) -> str:
    digest = hmac.new(
        secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return f"sha256={digest}"


def make_request(
    payload: bytes = PAYLOAD,
    signature: str | None = None,
    event: str | None = EVENT,
    secret: str | None = SECRET,
) -> Mock:
    request = Mock()

    request.body = AsyncMock(
        return_value=payload,
    )

    async def stream_payload():
        yield payload

    request.stream = Mock(
        side_effect=stream_payload,
    )

    headers: dict[str, str] = {}

    if signature is not None:
        headers["X-Hub-Signature-256"] = signature

    if event is not None:
        headers["X-GitHub-Event"] = event

    request.headers = headers

    state = SimpleNamespace()

    if secret is not None:
        state.github_webhook_secret = secret

    request.app = SimpleNamespace(
        state=state,
    )

    return request


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"hello",
        PAYLOAD,
        b'{"action":"synchronize"}',
        b"\x00\x01\xff",
        b"x" * 100_000,
        "Unicode payload: café".encode(),
    ],
)
def test_verify_valid_signature(
    payload: bytes,
) -> None:
    signature = sign_payload(payload)

    assert webhooks.verify_github_signature(
        payload,
        signature,
        SECRET,
    )


@pytest.mark.parametrize(
    "signature",
    [
        None,
        "",
        "invalid",
        "sha1=" + "a" * 40,
        "SHA256=" + "a" * 64,
        "sha512=" + "a" * 128,
        "sha256=",
        "sha256=invalid",
        "sha256=" + "0" * 64,
        "sha256=" + "g" * 64,
        "sha256=" + "a" * 63,
        "sha256=" + "a" * 65,
    ],
)
def test_verify_rejects_invalid_signature(
    signature: str | None,
) -> None:
    assert not webhooks.verify_github_signature(
        PAYLOAD,
        signature,
        SECRET,
    )


def test_verify_rejects_empty_secret() -> None:
    assert not webhooks.verify_github_signature(
        PAYLOAD,
        sign_payload(),
        "",
    )


def test_verify_rejects_wrong_secret() -> None:
    signature = sign_payload(
        secret="different-synthetic-secret",  # noqa: S106
    )

    assert not webhooks.verify_github_signature(
        PAYLOAD,
        signature,
        SECRET,
    )


@pytest.mark.parametrize(
    "modified_payload",
    [
        b"",
        PAYLOAD + b" ",
        PAYLOAD + b"\n",
        b'{"action":"closed","number":7}',
        b'{"action":"opened","number":8}',
    ],
)
def test_verify_rejects_modified_payload(
    modified_payload: bytes,
) -> None:
    assert not webhooks.verify_github_signature(
        modified_payload,
        sign_payload(),
        SECRET,
    )


def test_verify_uses_constant_time_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signature = sign_payload()

    compare = Mock(
        wraps=hmac.compare_digest,
    )

    monkeypatch.setattr(
        webhooks.hmac,
        "compare_digest",
        compare,
    )

    assert webhooks.verify_github_signature(
        PAYLOAD,
        signature,
        SECRET,
    )

    compare.assert_called_once_with(
        signature,
        signature,
    )


def test_verify_rejects_signature_with_whitespace() -> None:
    signature = sign_payload() + " "

    assert not webhooks.verify_github_signature(
        PAYLOAD,
        signature,
        SECRET,
    )


@pytest.mark.parametrize(
    "event",
    [
        "pull_request",
        "push",
        "ping",
        "issues",
    ],
)
def test_require_verified_webhook_returns_original_payload(
    event: str,
) -> None:
    request = make_request(
        signature=sign_payload(),
        event=event,
    )

    result = asyncio.run(
        webhooks.require_verified_webhook(
            request,
        )
    )

    assert result == PAYLOAD
    request.stream.assert_called_once()
    request.body.assert_not_awaited()


@pytest.mark.parametrize(
    "event",
    [None, ""],
)
def test_require_verified_webhook_rejects_missing_event(
    event: str | None,
) -> None:
    request = make_request(
        signature=sign_payload(),
        event=event,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            webhooks.require_verified_webhook(
                request,
            )
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "Missing GitHub event"


@pytest.mark.parametrize(
    "signature",
    [
        None,
        "",
        "invalid",
        "sha1=" + "a" * 40,
        "sha256=" + "0" * 64,
    ],
)
def test_require_verified_webhook_rejects_invalid_signature(
    signature: str | None,
) -> None:
    request = make_request(
        signature=signature,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            webhooks.require_verified_webhook(
                request,
            )
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == ("Invalid webhook signature")


@pytest.mark.parametrize(
    "secret",
    [
        None,
        "",
        "different-synthetic-secret",
    ],
)
def test_require_verified_webhook_rejects_invalid_secret(
    secret: str | None,
) -> None:
    request = make_request(
        signature=sign_payload(),
        secret=secret,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            webhooks.require_verified_webhook(
                request,
            )
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == ("Invalid webhook signature")


def test_require_verified_webhook_rejects_tampered_body() -> None:
    request = make_request(
        payload=PAYLOAD + b"\n",
        signature=sign_payload(),
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            webhooks.require_verified_webhook(
                request,
            )
        )

    assert exc.value.status_code == 401


def test_require_verified_webhook_accepts_signed_empty_body() -> None:
    request = make_request(
        payload=b"",
        signature=sign_payload(b""),
    )

    result = asyncio.run(
        webhooks.require_verified_webhook(
            request,
        )
    )

    assert result == b""


def test_require_verified_webhook_preserves_raw_bytes() -> None:
    payload = b'{ "action" : "opened" }\r\n'

    request = make_request(
        payload=payload,
        signature=sign_payload(payload),
    )

    result = asyncio.run(
        webhooks.require_verified_webhook(
            request,
        )
    )

    assert result == payload


def test_require_verified_webhook_propagates_body_read_failure() -> None:
    request = make_request(
        signature=sign_payload(),
    )

    request.stream.side_effect = RuntimeError(
        "Synthetic body read failure",
    )

    with pytest.raises(
        RuntimeError,
        match="Synthetic body read failure",
    ):
        asyncio.run(
            webhooks.require_verified_webhook(
                request,
            )
        )


@pytest.mark.parametrize(
    "signature",
    [
        "sha256=" + "é" * 64,
        "sha256=" + "中" * 64,
        "sha256=" + "🔒" * 64,
        "sha256=" + "a" * 63 + "\x00",
        "sha256=" + "A" * 64,
        sign_payload() + "\n",
        " " + sign_payload(),
    ],
)
def test_verify_rejects_malformed_signature(
    signature: str,
) -> None:
    assert not webhooks.verify_github_signature(
        PAYLOAD,
        signature,
        SECRET,
    )


@pytest.mark.parametrize(
    "secret",
    [" ", "   ", "\t", "\n"],
)
def test_verify_rejects_blank_secret(
    secret: str,
) -> None:
    assert not webhooks.verify_github_signature(
        PAYLOAD,
        sign_payload(),
        secret,
    )


@pytest.mark.parametrize(
    "event",
    [" ", "   ", "\t", "\n"],
)
def test_require_verified_webhook_rejects_blank_event(
    event: str,
) -> None:
    request = make_request(
        signature=sign_payload(),
        event=event,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 400
    assert exc.value.detail == "Missing GitHub event"

    request.stream.assert_not_called()


@pytest.mark.parametrize(
    "secret",
    [" ", "   ", "\t", "\n"],
)
def test_require_verified_webhook_rejects_blank_secret(
    secret: str,
) -> None:
    request = make_request(
        signature=sign_payload(),
        secret=secret,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 401

    request.stream.assert_not_called()


@pytest.mark.parametrize(
    "signature",
    [
        "sha256=" + "é" * 64,
        "sha256=" + "中" * 64,
        "sha256=" + "🔒" * 64,
        "sha256=" + "a" * 63 + "\x00",
    ],
)
def test_require_verified_webhook_rejects_non_ascii_signature(
    signature: str,
) -> None:
    request = make_request(
        signature=signature,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 401

    request.stream.assert_not_called()


@pytest.mark.parametrize(
    "secret",
    [123, True, [], {}, b"invalid-secret"],
)
def test_require_verified_webhook_rejects_invalid_secret_type(
    secret: object,
) -> None:
    request = make_request(
        signature=sign_payload(),
    )

    request.app.state.github_webhook_secret = secret

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 401

    request.stream.assert_not_called()


@pytest.mark.parametrize(
    "signature",
    [None, "", "invalid", "sha256=" + "g" * 64],
)
def test_invalid_signature_format_rejected_before_body_read(
    signature: str | None,
) -> None:
    request = make_request(
        signature=signature,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 401

    request.stream.assert_not_called()


@pytest.mark.parametrize(
    "size",
    [0, 1, 1024, webhooks.MAX_WEBHOOK_BODY_BYTES],
)
def test_webhook_accepts_payload_within_size_limit(
    size: int,
) -> None:
    payload = b"x" * size

    request = make_request(
        payload=payload,
        signature=sign_payload(payload),
    )

    result = asyncio.run(webhooks.require_verified_webhook(request))

    assert result == payload


@pytest.mark.parametrize(
    "size",
    [
        webhooks.MAX_WEBHOOK_BODY_BYTES + 1,
        webhooks.MAX_WEBHOOK_BODY_BYTES * 2,
    ],
)
def test_webhook_rejects_oversized_payload(
    size: int,
) -> None:
    payload = b"x" * size

    request = make_request(
        payload=payload,
        signature=sign_payload(payload),
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 413
    assert exc.value.detail == ("Webhook payload exceeds size limit")


def test_webhook_preserves_multiple_body_chunks() -> None:
    chunks = [
        b'{"action":',
        b'"opened",',
        b'"number":7}',
    ]

    payload = b"".join(chunks)

    request = make_request(
        signature=sign_payload(payload),
    )

    async def stream_chunks():
        for chunk in chunks:
            yield chunk

    request.stream = Mock(
        side_effect=stream_chunks,
    )

    result = asyncio.run(webhooks.require_verified_webhook(request))

    assert result == payload


def test_webhook_rejects_aggregate_chunk_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        webhooks,
        "MAX_WEBHOOK_BODY_BYTES",
        10,
    )

    request = make_request(
        signature=sign_payload(b"x" * 12),
    )

    consumed: list[int] = []

    async def stream_chunks():
        for index in range(4):
            consumed.append(index)
            yield b"xxx"

    request.stream = Mock(
        side_effect=stream_chunks,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 413
    assert consumed == [0, 1, 2, 3]


def test_webhook_stops_reading_after_size_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        webhooks,
        "MAX_WEBHOOK_BODY_BYTES",
        5,
    )

    request = make_request(
        signature=sign_payload(b"abcdefghi"),
    )

    consumed: list[int] = []

    async def stream_chunks():
        for index in range(3):
            consumed.append(index)
            yield b"abc"

    request.stream = Mock(
        side_effect=stream_chunks,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(webhooks.require_verified_webhook(request))

    assert exc.value.status_code == 413
    assert consumed == [0, 1]


def test_webhook_preserves_unicode_secret() -> None:
    secret = "synthetic-café-secret"  # noqa: S105

    request = make_request(
        signature=sign_payload(
            secret=secret,
        ),
        secret=secret,
    )

    result = asyncio.run(webhooks.require_verified_webhook(request))

    assert result == PAYLOAD
