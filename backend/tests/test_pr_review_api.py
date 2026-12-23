from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import reviews
from app.auth import get_current_user
from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import ReviewStatus
from app.services.review_identity import build_pr_review_key


@pytest.fixture
def environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:
    author_id = uuid.uuid4()
    repository_id = uuid.uuid4()
    pull_request_id = uuid.uuid4()

    repository = SimpleNamespace(
        id=repository_id,
        owner_id=author_id,
        github_id=123,
        full_name="personal-owner/demo",
    )

    pull_request = SimpleNamespace(
        id=pull_request_id,
        repository_id=repository_id,
        github_number=7,
    )

    account = SimpleNamespace(
        id=author_id,
        github_access_token_encrypted="mock-encrypted-token",  # noqa: S106
    )

    session = AsyncMock()
    session.add = Mock()
    session.scalar.side_effect = [
        repository,
        pull_request,
        None,
    ]
    session.get.return_value = account

    github = AsyncMock()

    github.get_user.return_value = {
        "login": "personal-owner",
    }

    github.get_repository.return_value = {
        "id": 123,
        "full_name": "personal-owner/demo",
        "owner": {
            "login": "personal-owner",
            "type": "User",
        },
    }

    github.get_pull_request.return_value = {
        "number": 7,
        "state": "open",
        "head": {"sha": "head-sha"},
        "base": {"sha": "base-sha"},
        "changed_files": 1,
    }

    github.get_changed_files.return_value = [
        {
            "filename": "src/main.py",
            "status": "modified",
            "patch": "@@ -1,0 +1,1 @@\n+print('hello')",
            "additions": 1,
            "deletions": 0,
        }
    ]

    settings = Settings(app_env="test")

    decrypt = Mock(return_value="mock-github-token")
    github_factory = Mock(return_value=github)
    enqueue = AsyncMock()

    monkeypatch.setattr(
        reviews,
        "get_settings",
        lambda: settings,
    )

    monkeypatch.setattr(
        reviews,
        "decrypt_secret",
        decrypt,
    )

    monkeypatch.setattr(
        reviews,
        "GitHubClient",
        github_factory,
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
        yield SimpleNamespace(
            client=client,
            session=session,
            github=github,
            github_factory=github_factory,
            decrypt=decrypt,
            enqueue=enqueue,
            author_id=author_id,
            repository=repository,
            pull_request=pull_request,
            account=account,
            settings=settings,
            body={
                "repository_id": str(repository_id),
                "pull_request_id": str(pull_request_id),
            },
        )


def prepare(environment: Any) -> Any:
    return environment.client.post(
        "/api/v1/reviews/prepare-pr",
        json=environment.body,
    )


def reset_queries(
    environment: Any,
    existing: Any = None,
) -> None:
    environment.session.scalar.side_effect = [
        environment.repository,
        environment.pull_request,
        existing,
    ]


def assert_no_side_effects(environment: Any) -> None:
    environment.session.add.assert_not_called()
    environment.session.commit.assert_not_awaited()
    environment.session.flush.assert_not_awaited()
    environment.session.delete.assert_not_awaited()
    environment.enqueue.assert_not_awaited()
    environment.github.create_review.assert_not_awaited()


def test_prepare_personal_pr(environment: Any) -> None:
    response = prepare(environment)

    assert response.status_code == 200

    data = response.json()

    assert data["input_type"] == "github_pr"
    assert data["repository_name"] == "personal-owner/demo"
    assert data["repository_id"] == str(environment.repository.id)
    assert data["pull_request_id"] == str(environment.pull_request.id)
    assert data["pull_number"] == 7
    assert data["head_sha"] == "head-sha"
    assert data["base_sha"] == "base-sha"
    assert data["execution_enabled"] is False
    assert data["existing_review_id"] is None
    assert data["existing_review_status"] is None

    assert data["ingestion"]["complete"] is True
    assert data["ingestion"]["chunk_count"] == 1
    assert data["ingestion"]["accepted_files"] == 1

    assert_no_side_effects(environment)


def test_repository_not_found(environment: Any) -> None:
    environment.session.scalar.side_effect = [None]

    response = prepare(environment)

    assert response.status_code == 404
    environment.github_factory.assert_not_called()

    assert_no_side_effects(environment)


def test_pull_request_not_found(environment: Any) -> None:
    environment.session.scalar.side_effect = [
        environment.repository,
        None,
    ]

    response = prepare(environment)

    assert response.status_code == 404
    environment.github_factory.assert_not_called()

    assert_no_side_effects(environment)


def test_missing_account(environment: Any) -> None:
    environment.session.get.return_value = None

    response = prepare(environment)

    assert response.status_code == 401
    environment.decrypt.assert_not_called()
    environment.github_factory.assert_not_called()

    assert_no_side_effects(environment)


def test_missing_github_token(environment: Any) -> None:
    environment.account.github_access_token_encrypted = None

    response = prepare(environment)

    assert response.status_code == 401
    environment.decrypt.assert_not_called()

    assert_no_side_effects(environment)


def test_organization_repository(environment: Any) -> None:
    environment.github.get_repository.return_value["owner"]["type"] = "Organization"

    response = prepare(environment)

    assert response.status_code == 403
    environment.github.get_changed_files.assert_not_awaited()

    assert_no_side_effects(environment)


def test_non_personal_repository(environment: Any) -> None:
    environment.github.get_user.return_value = {
        "login": "another-owner",
    }

    response = prepare(environment)

    assert response.status_code == 403
    environment.github.get_repository.assert_not_awaited()
    environment.github.get_changed_files.assert_not_awaited()

    assert_no_side_effects(environment)


def test_closed_pull_request(environment: Any) -> None:
    environment.github.get_pull_request.return_value["state"] = "closed"

    response = prepare(environment)

    assert response.status_code == 409
    environment.github.get_changed_files.assert_not_awaited()

    assert_no_side_effects(environment)


def test_aggregate_size_limit(environment: Any) -> None:
    environment.settings.max_review_size_kb = 1

    environment.github.get_pull_request.return_value["changed_files"] = 2

    environment.github.get_changed_files.return_value = [
        {
            "filename": "first.py",
            "status": "modified",
            "patch": "@@ -1,0 +1,1 @@\n+" + "x" * 600,
            "additions": 1,
            "deletions": 0,
        },
        {
            "filename": "second.py",
            "status": "modified",
            "patch": "@@ -1,0 +1,1 @@\n+" + "y" * 600,
            "additions": 1,
            "deletions": 0,
        },
    ]

    response = prepare(environment)

    assert response.status_code == 413

    assert_no_side_effects(environment)


def test_invalid_structured_payload(
    environment: Any,
) -> None:
    environment.github.get_changed_files.return_value[0]["filename"] = "../outside.py"

    response = prepare(environment)

    assert response.status_code == 422

    assert response.json()["error"]["message"] == ("Prepared pull request payload is invalid")

    assert_no_side_effects(environment)


def test_canonical_pr_identity(environment: Any) -> None:
    response = prepare(environment)

    assert response.status_code == 200

    expected = build_pr_review_key(
        author_id=environment.author_id,
        repository_id=environment.repository.id,
        pull_request_id=environment.pull_request.id,
        head_sha="head-sha",
        base_sha="base-sha",
    )

    assert response.json()["idempotency_key"] == expected

    assert_no_side_effects(environment)


def test_same_revision_same_key(environment: Any) -> None:
    first = prepare(environment)

    reset_queries(environment)

    second = prepare(environment)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["idempotency_key"] == second.json()["idempotency_key"]

    assert_no_side_effects(environment)


@pytest.mark.parametrize("revision", ["head", "base"])
def test_changed_revision_changes_key(
    environment: Any,
    revision: str,
) -> None:
    first = prepare(environment)

    reset_queries(environment)

    environment.github.get_pull_request.return_value[revision]["sha"] = "updated-sha"

    second = prepare(environment)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["idempotency_key"] != second.json()["idempotency_key"]

    assert_no_side_effects(environment)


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

    reset_queries(environment, existing)

    response = prepare(environment)

    assert response.status_code == 200

    data = response.json()

    assert data["existing_review_id"] == str(existing.id)
    assert data["existing_review_status"] == status.value

    assert_no_side_effects(environment)


@pytest.mark.parametrize(
    "field",
    ["repository_id", "pull_request_id"],
)
def test_invalid_uuid(
    environment: Any,
    field: str,
) -> None:
    environment.body[field] = "invalid-uuid"

    response = prepare(environment)

    assert response.status_code == 422
    environment.session.scalar.assert_not_awaited()
    environment.github_factory.assert_not_called()

    assert_no_side_effects(environment)


def test_response_does_not_expose_sensitive_data(
    environment: Any,
) -> None:
    response = prepare(environment)

    assert response.status_code == 200

    assert "mock-github-token" not in response.text
    assert "mock-encrypted-token" not in response.text
    assert "print('hello')" not in response.text
    assert "chunks" not in response.json()

    assert_no_side_effects(environment)
