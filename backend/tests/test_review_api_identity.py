from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.api.v1 import reviews
from app.auth import get_current_user
from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import ReviewStatus
from app.services.review_identity import build_manual_review_key


@pytest.fixture
def environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:
    author_id = uuid.uuid4()

    repository = SimpleNamespace(
        id=uuid.uuid4(),
        owner_id=author_id,
        full_name="personal-owner/demo",
    )

    pull_request = SimpleNamespace(
        id=uuid.uuid4(),
        repository_id=repository.id,
        github_number=7,
    )

    session = AsyncMock()
    session.add = Mock()
    session.get.return_value = repository
    session.scalar.return_value = None

    redis = AsyncMock()
    enqueue = AsyncMock(return_value="mock-job-id")

    settings = Settings(app_env="test")

    monkeypatch.setattr(
        reviews,
        "get_settings",
        lambda: settings,
    )

    monkeypatch.setattr(
        reviews,
        "enqueue_review",
        enqueue,
    )

    app = create_app(settings)

    async def current_user() -> dict[str, str]:
        return {"id": str(author_id)}

    async def database() -> Any:
        yield session

    app.dependency_overrides[get_current_user] = current_user
    app.dependency_overrides[get_session] = database

    with TestClient(app) as client:
        monkeypatch.setattr(
            app.state.resources,
            "redis",
            redis,
        )

        yield SimpleNamespace(
            client=client,
            session=session,
            redis=redis,
            enqueue=enqueue,
            author_id=author_id,
            repository=repository,
            pull_request=pull_request,
            settings=settings,
            body={
                "repository_id": str(repository.id),
                "input_type": "manual",
                "code": "print('hello')",
                "file_path": "main.py",
                "idempotency_key": "manual-test",
            },
        )


def submit(environment: Any) -> Any:
    return environment.client.post(
        "/api/v1/reviews",
        json=environment.body,
    )


def assert_not_queued(environment: Any) -> None:
    environment.session.add.assert_not_called()
    environment.session.commit.assert_not_awaited()
    environment.enqueue.assert_not_awaited()
    environment.redis.set.assert_not_awaited()


def test_create_manual_review(environment: Any) -> None:
    response = submit(environment)

    assert response.status_code == 200
    assert response.json()["status"] == "pending"

    stored = environment.session.add.call_args.args[0]

    assert str(stored.id) == response.json()["review_id"]
    assert stored.author_id == environment.author_id
    assert stored.repository_id == environment.repository.id
    assert stored.pull_request_id is None
    assert stored.status == ReviewStatus.pending

    environment.session.commit.assert_awaited_once()
    environment.enqueue.assert_awaited_once()

    assert environment.enqueue.call_args.kwargs["input_type"] == "manual"


def test_canonical_manual_key(environment: Any) -> None:
    response = submit(environment)

    assert response.status_code == 200

    stored = environment.session.add.call_args.args[0]

    expected = build_manual_review_key(
        author_id=environment.author_id,
        repository_id=environment.repository.id,
        code=environment.body["code"],
        file_path=environment.body["file_path"],
        client_key=environment.body["idempotency_key"],
    )

    assert stored.idempotency_key == expected

    assert environment.enqueue.call_args.kwargs["idempotency_key"] == expected


def test_duplicate_manual_request(environment: Any) -> None:
    first = submit(environment)

    assert first.status_code == 200

    stored = environment.session.add.call_args.args[0]

    environment.session.scalar.return_value = stored

    second = submit(environment)

    assert second.status_code == 200
    assert first.json()["review_id"] == second.json()["review_id"]

    environment.session.add.assert_called_once()
    environment.session.commit.assert_awaited_once()
    environment.enqueue.assert_awaited_once()


@pytest.mark.parametrize(
    "status",
    [
        ReviewStatus.pending,
        ReviewStatus.running,
        ReviewStatus.completed,
        ReviewStatus.failed,
        ReviewStatus.cancelled,
    ],
)
def test_existing_review_status(
    environment: Any,
    status: ReviewStatus,
) -> None:
    existing = SimpleNamespace(
        id=uuid.uuid4(),
        status=status,
    )

    environment.session.scalar.return_value = existing

    response = submit(environment)

    assert response.status_code == 200
    assert response.json()["review_id"] == str(existing.id)
    assert response.json()["status"] == status.value

    assert_not_queued(environment)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("code", "print('updated')"),
        ("file_path", "updated.py"),
        ("idempotency_key", "another-client-key"),
    ],
)
def test_changed_input_changes_identity(
    environment: Any,
    field: str,
    value: str,
) -> None:
    first = submit(environment)

    assert first.status_code == 200

    first_record = environment.session.add.call_args.args[0]

    environment.body[field] = value

    second = submit(environment)

    assert second.status_code == 200

    second_record = environment.session.add.call_args.args[0]

    assert first_record.id != second_record.id

    assert first_record.idempotency_key != second_record.idempotency_key

    assert environment.enqueue.await_count == 2


@pytest.mark.parametrize("code", ["", "   ", "\n"])
def test_empty_manual_code(
    environment: Any,
    code: str,
) -> None:
    environment.body["code"] = code

    response = submit(environment)

    assert response.status_code == 422

    assert_not_queued(environment)


def test_oversized_manual_code(environment: Any) -> None:
    environment.settings.max_review_size_kb = 1
    environment.body["code"] = "x" * 1025

    response = submit(environment)

    assert response.status_code == 413

    assert_not_queued(environment)


def test_unknown_repository(environment: Any) -> None:
    environment.session.get.return_value = None

    response = submit(environment)

    assert response.status_code == 404

    assert_not_queued(environment)


def test_repository_owned_by_another_user(
    environment: Any,
) -> None:
    environment.repository.owner_id = uuid.uuid4()

    response = submit(environment)

    assert response.status_code == 403

    assert_not_queued(environment)


def test_repository_full_name(environment: Any) -> None:
    environment.body["repository_id"] = environment.repository.full_name

    environment.session.scalar.side_effect = [
        environment.repository,
        None,
    ]

    response = submit(environment)

    assert response.status_code == 200

    stored = environment.session.add.call_args.args[0]

    assert stored.repository_id == environment.repository.id


@pytest.mark.parametrize(
    "identifier_type",
    ["uuid", "number"],
)
def test_valid_pull_request(
    environment: Any,
    identifier_type: str,
) -> None:
    environment.body["pull_request_id"] = (
        str(environment.pull_request.id) if identifier_type == "uuid" else "7"
    )

    environment.session.scalar.side_effect = [
        environment.pull_request,
        None,
    ]

    response = submit(environment)

    assert response.status_code == 200

    stored = environment.session.add.call_args.args[0]

    assert stored.pull_request_id == environment.pull_request.id


@pytest.mark.parametrize(
    "identifier",
    ["", "abc", "0", "-1", "1234567890"],
)
def test_invalid_pull_request_identifier(
    environment: Any,
    identifier: str,
) -> None:
    environment.body["pull_request_id"] = identifier

    response = submit(environment)

    assert response.status_code == 422

    assert_not_queued(environment)


def test_unknown_pull_request(environment: Any) -> None:
    environment.body["pull_request_id"] = str(uuid.uuid4())

    environment.session.scalar.return_value = None

    response = submit(environment)

    assert response.status_code == 404

    assert_not_queued(environment)


def test_structured_execution_disabled(
    environment: Any,
) -> None:
    environment.body["input_type"] = "github_pr"

    response = submit(environment)

    assert response.status_code == 503

    assert_not_queued(environment)


def test_invalid_input_type(environment: Any) -> None:
    environment.body["input_type"] = "unknown"

    response = submit(environment)

    assert response.status_code == 422

    assert_not_queued(environment)


def test_duplicate_insert_conflict(
    environment: Any,
) -> None:
    existing = SimpleNamespace(
        id=uuid.uuid4(),
        status=ReviewStatus.completed,
    )

    environment.session.scalar.side_effect = [
        None,
        existing,
    ]

    environment.session.commit.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("duplicate key"),
    )

    response = submit(environment)

    assert response.status_code == 200
    assert response.json()["review_id"] == str(existing.id)
    assert response.json()["status"] == "completed"

    environment.session.rollback.assert_awaited_once()
    environment.enqueue.assert_not_awaited()
    environment.redis.set.assert_not_awaited()


def test_queue_failure_marks_review_failed(
    environment: Any,
) -> None:
    stored = SimpleNamespace(
        status=ReviewStatus.pending,
        error=None,
    )

    environment.session.get.side_effect = [
        environment.repository,
        stored,
    ]

    environment.enqueue.side_effect = RuntimeError("Queue unavailable")

    response = submit(environment)

    assert response.status_code == 503
    assert stored.status == ReviewStatus.failed
    assert stored.error == "ReviewQueueError"

    assert environment.session.commit.await_count == 2

    environment.enqueue.assert_awaited_once()

    assert response.json()["error"]["message"] == ("Unable to queue review")


def test_redis_failure_marks_review_failed(
    environment: Any,
) -> None:
    stored = SimpleNamespace(
        status=ReviewStatus.pending,
        error=None,
    )

    environment.session.get.side_effect = [
        environment.repository,
        stored,
    ]

    environment.redis.set.side_effect = ConnectionError("Redis unavailable")

    response = submit(environment)

    assert response.status_code == 503
    assert stored.status == ReviewStatus.failed
    assert stored.error == "ReviewQueueError"

    assert environment.session.commit.await_count == 2

    environment.enqueue.assert_not_awaited()
