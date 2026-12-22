from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.api.v1 import reviews
from app.auth import get_current_user
from app.core.config import get_settings
from app.core.resources import open_resources
from app.main import create_app
from app.models import (
    AgentExecution,
    PullRequest,
    Repository,
    Review,
    ReviewFinding,
    ReviewStatus,
    User,
)

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1",
)


@pytest.fixture
def environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:
    settings = get_settings()

    author_id = uuid.uuid4()
    other_author_id = uuid.uuid4()

    repository_id = uuid.uuid4()
    second_repository_id = uuid.uuid4()
    other_repository_id = uuid.uuid4()

    pull_request_id = uuid.uuid4()
    second_pull_request_id = uuid.uuid4()

    author_name = f"integration-{author_id}"
    other_name = f"integration-{other_author_id}"

    async def setup() -> None:
        async with open_resources(settings) as resources:
            async with resources.sessions() as session:
                session.add_all(
                    [
                        User(
                            id=author_id,
                            github_id=(1_000_000_000 + author_id.int % 400_000_000),
                            username=author_name,
                        ),
                        User(
                            id=other_author_id,
                            github_id=(1_400_000_000 + other_author_id.int % 400_000_000),
                            username=other_name,
                        ),
                    ]
                )

                await session.flush()

                session.add_all(
                    [
                        Repository(
                            id=repository_id,
                            owner_id=author_id,
                            github_id=(repository_id.int % 1_000_000_000),
                            full_name=f"{author_name}/demo",
                            default_branch="main",
                        ),
                        Repository(
                            id=second_repository_id,
                            owner_id=author_id,
                            github_id=(second_repository_id.int % 1_000_000_000),
                            full_name=f"{author_name}/second",
                            default_branch="main",
                        ),
                        Repository(
                            id=other_repository_id,
                            owner_id=other_author_id,
                            github_id=(other_repository_id.int % 1_000_000_000),
                            full_name=f"{other_name}/demo",
                            default_branch="main",
                        ),
                    ]
                )

                await session.flush()

                session.add_all(
                    [
                        PullRequest(
                            id=pull_request_id,
                            repository_id=repository_id,
                            github_number=7,
                            title="Integration test PR",
                            head_sha="a" * 40,
                            base_sha="b" * 40,
                            head_ref="feature/test",
                            base_ref="main",
                            state="open",
                        ),
                        PullRequest(
                            id=second_pull_request_id,
                            repository_id=second_repository_id,
                            github_number=8,
                            title="Second integration test PR",
                            head_sha="c" * 40,
                            base_sha="d" * 40,
                            head_ref="feature/second",
                            base_ref="main",
                            state="open",
                        ),
                    ]
                )

                await session.commit()

    async def cleanup() -> None:
        async with open_resources(settings) as resources:
            async with resources.sessions() as session:
                review_ids = list(
                    await session.scalars(
                        select(Review.id).where(Review.author_id.in_([author_id, other_author_id]))
                    )
                )

                if review_ids:
                    await session.execute(
                        delete(ReviewFinding).where(ReviewFinding.review_id.in_(review_ids))
                    )

                    await session.execute(
                        delete(AgentExecution).where(AgentExecution.review_id.in_(review_ids))
                    )

                    await session.execute(delete(Review).where(Review.id.in_(review_ids)))

                await session.execute(
                    delete(PullRequest).where(
                        PullRequest.id.in_(
                            [
                                pull_request_id,
                                second_pull_request_id,
                            ]
                        )
                    )
                )

                await session.execute(
                    delete(Repository).where(
                        Repository.id.in_(
                            [
                                repository_id,
                                second_repository_id,
                                other_repository_id,
                            ]
                        )
                    )
                )

                await session.execute(delete(User).where(User.id.in_([author_id, other_author_id])))

                await session.commit()

    async def stored_reviews() -> list[Review]:
        async with open_resources(settings) as resources:
            async with resources.sessions() as session:
                return list(
                    await session.scalars(select(Review).where(Review.author_id == author_id))
                )

    enqueue = AsyncMock(return_value="integration-job")
    redis = AsyncMock()

    monkeypatch.setattr(
        reviews,
        "enqueue_review",
        enqueue,
    )

    app = create_app(settings)

    async def current_user() -> dict[str, str]:
        return {"id": str(author_id)}

    app.dependency_overrides[get_current_user] = current_user

    try:
        asyncio.run(setup())

        with TestClient(app) as client:
            monkeypatch.setattr(
                app.state.resources,
                "redis",
                redis,
            )

            yield SimpleNamespace(
                client=client,
                author_id=author_id,
                repository_id=repository_id,
                second_repository_id=second_repository_id,
                other_repository_id=other_repository_id,
                pull_request_id=pull_request_id,
                second_pull_request_id=second_pull_request_id,
                enqueue=enqueue,
                redis=redis,
                stored_reviews=lambda: asyncio.run(stored_reviews()),
                body={
                    "repository_id": str(repository_id),
                    "input_type": "manual",
                    "code": "print('integration test')",
                    "file_path": "main.py",
                    "idempotency_key": "integration-test",
                },
            )

    finally:
        asyncio.run(cleanup())


def submit(environment: Any) -> Any:
    return environment.client.post(
        "/api/v1/reviews",
        json=environment.body,
    )


def test_duplicate_request_real_database(
    environment: Any,
) -> None:
    first = submit(environment)
    second = submit(environment)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["review_id"] == second.json()["review_id"]

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert str(stored[0].id) == first.json()["review_id"]

    environment.enqueue.assert_awaited_once()


def test_changed_code_creates_new_review(
    environment: Any,
) -> None:
    first = submit(environment)

    environment.body["code"] = "print('changed code')"

    second = submit(environment)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["review_id"] != second.json()["review_id"]

    stored = environment.stored_reviews()

    assert len(stored) == 2
    assert len({row.idempotency_key for row in stored}) == 2

    assert environment.enqueue.await_count == 2


def test_concurrent_duplicate_requests(
    environment: Any,
) -> None:
    def request() -> Any:
        return submit(environment)

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(request) for _ in range(4)]

        responses = [future.result(timeout=30) for future in futures]

    assert all(response.status_code == 200 for response in responses)

    review_ids = {response.json()["review_id"] for response in responses}

    assert len(review_ids) == 1
    assert len(environment.stored_reviews()) == 1

    environment.enqueue.assert_awaited_once()


def test_foreign_repository_rejected(
    environment: Any,
) -> None:
    environment.body["repository_id"] = str(environment.other_repository_id)

    response = submit(environment)

    assert response.status_code == 403
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_cross_repository_pr_rejected(
    environment: Any,
) -> None:
    environment.body["pull_request_id"] = str(environment.second_pull_request_id)

    response = submit(environment)

    assert response.status_code == 404
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_cross_repository_pr_number_rejected(
    environment: Any,
) -> None:
    environment.body["pull_request_id"] = "8"

    response = submit(environment)

    assert response.status_code == 404
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_pr_uuid_and_number_share_identity(
    environment: Any,
) -> None:
    environment.body["pull_request_id"] = str(environment.pull_request_id)

    first = submit(environment)

    environment.body["pull_request_id"] = "7"

    second = submit(environment)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["review_id"] == second.json()["review_id"]

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].pull_request_id == environment.pull_request_id

    environment.enqueue.assert_awaited_once()


def test_prepare_foreign_repository_rejected(
    environment: Any,
) -> None:
    response = environment.client.post(
        "/api/v1/reviews/prepare-pr",
        json={
            "repository_id": str(environment.other_repository_id),
            "pull_request_id": str(environment.pull_request_id),
        },
    )

    assert response.status_code == 404
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_prepare_cross_repository_pr_rejected(
    environment: Any,
) -> None:
    response = environment.client.post(
        "/api/v1/reviews/prepare-pr",
        json={
            "repository_id": str(environment.repository_id),
            "pull_request_id": str(environment.second_pull_request_id),
        },
    )

    assert response.status_code == 404
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_prepare_missing_github_token(
    environment: Any,
) -> None:
    response = environment.client.post(
        "/api/v1/reviews/prepare-pr",
        json={
            "repository_id": str(environment.repository_id),
            "pull_request_id": str(environment.pull_request_id),
        },
    )

    assert response.status_code == 401
    assert environment.stored_reviews() == []

    environment.enqueue.assert_not_awaited()


def test_queue_failure_persisted(
    environment: Any,
) -> None:
    environment.enqueue.side_effect = RuntimeError("Simulated queue failure")

    response = submit(environment)

    assert response.status_code == 503

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.failed
    assert stored[0].error == "ReviewQueueError"

    duplicate = submit(environment)

    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "failed"
    assert duplicate.json()["review_id"] == str(stored[0].id)

    environment.enqueue.assert_awaited_once()


def test_redis_failure_persisted(
    environment: Any,
) -> None:
    environment.redis.set.side_effect = ConnectionError("Simulated Redis failure")

    response = submit(environment)

    assert response.status_code == 503

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.failed
    assert stored[0].error == "ReviewQueueError"

    environment.enqueue.assert_not_awaited()


def set_integration_review_status(
    review_id: uuid.UUID,
    status: ReviewStatus,
) -> None:
    async def update_status() -> None:
        async with open_resources(get_settings()) as resources:
            async with resources.sessions() as session:
                review = await session.get(Review, review_id)

                assert review is not None

                review.status = status

                await session.commit()

    asyncio.run(update_status())


@pytest.mark.parametrize(
    "initial_status",
    [
        ReviewStatus.pending,
        ReviewStatus.running,
    ],
)
def test_cancel_active_review(
    environment: Any,
    initial_status: ReviewStatus,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = uuid.UUID(created.json()["review_id"])

    set_integration_review_status(
        review_id,
        initial_status,
    )

    environment.redis.reset_mock()

    response = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.cancelled
    assert stored[0].error is None

    environment.redis.set.assert_awaited_once_with(
        f"review:status:{review_id}",
        "cancelled",
        ex=86400,
    )

    environment.redis.delete.assert_awaited_once_with(
        f"review:result:{review_id}",
        f"review:error:{review_id}",
    )


def test_repeated_cancellation_is_idempotent(
    environment: Any,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = created.json()["review_id"]

    first = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    second = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.cancelled


@pytest.mark.parametrize(
    "terminal_status",
    [
        ReviewStatus.completed,
        ReviewStatus.failed,
    ],
)
def test_cancel_terminal_review_rejected(
    environment: Any,
    terminal_status: ReviewStatus,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = uuid.UUID(created.json()["review_id"])

    set_integration_review_status(
        review_id,
        terminal_status,
    )

    environment.redis.reset_mock()

    response = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    assert response.status_code == 409

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == terminal_status

    environment.redis.set.assert_not_awaited()
    environment.redis.delete.assert_not_awaited()


def test_cancel_foreign_review_rejected(
    environment: Any,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = created.json()["review_id"]

    app = environment.client.app

    original_override = app.dependency_overrides[get_current_user]

    async def foreign_user() -> dict[str, str]:
        return {"id": str(uuid.uuid4())}

    environment.redis.reset_mock()

    try:
        app.dependency_overrides[get_current_user] = foreign_user

        response = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

        assert response.status_code == 403

    finally:
        app.dependency_overrides[get_current_user] = original_override

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.pending

    environment.redis.set.assert_not_awaited()


@pytest.mark.parametrize(
    "review_id",
    [
        "invalid-review-id",
        str(uuid.uuid4()),
    ],
)
def test_cancel_unknown_review(
    environment: Any,
    review_id: str,
) -> None:
    response = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    assert response.status_code == 404
    assert environment.stored_reviews() == []


def test_cancel_survives_redis_failure(
    environment: Any,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = created.json()["review_id"]

    environment.redis.set.side_effect = ConnectionError("Simulated cancellation cache failure")

    response = environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.cancelled
    assert stored[0].error is None


def test_concurrent_cancellation_requests(
    environment: Any,
) -> None:
    created = submit(environment)

    assert created.status_code == 200

    review_id = created.json()["review_id"]

    def cancel() -> Any:
        return environment.client.post(f"/api/v1/reviews/{review_id}/cancel")

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(cancel) for _ in range(4)]

        responses = [future.result(timeout=30) for future in futures]

    assert all(response.status_code == 200 for response in responses)

    assert all(response.json()["status"] == "cancelled" for response in responses)

    stored = environment.stored_reviews()

    assert len(stored) == 1
    assert stored[0].status == ReviewStatus.cancelled
