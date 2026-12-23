from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.ai.limits import ReviewSizeLimitError
from app.api.v1 import pull_requests
from app.models import PullRequest, Repository, User

USER_ID = uuid.UUID("20000000-0000-4000-8000-000000000001")
REPOSITORY_ID = uuid.UUID("20000000-0000-4000-8000-000000000002")
PR_ID = uuid.UUID("20000000-0000-4000-8000-000000000003")

OWNER = "synthetic-owner"
REPO = "calculator"
FULL_NAME = f"{OWNER}/{REPO}"
CURRENT_USER = {"id": str(USER_ID)}

HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40


def github_pr(
    number: int = 7,
    title: str = "Calculator update",
    state: str = "open",
) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "state": state,
        "head": {
            "sha": HEAD_SHA,
            "ref": "feature/calculator",
        },
        "base": {
            "sha": BASE_SHA,
            "ref": "main",
        },
    }


def persisted_pr(
    number: int = 7,
    state: str = "open",
) -> PullRequest:
    return PullRequest(
        id=PR_ID,
        repository_id=REPOSITORY_ID,
        github_number=number,
        title="Calculator update",
        head_sha=HEAD_SHA,
        base_sha=BASE_SHA,
        head_ref="feature/calculator",
        base_ref="main",
        state=state,
    )


@pytest.fixture
def repository() -> Repository:
    return Repository(
        id=REPOSITORY_ID,
        owner_id=USER_ID,
        github_id=100,
        full_name=FULL_NAME,
        default_branch="main",
        private=False,
    )


@pytest.fixture
def session(repository: Repository) -> Mock:
    fake = Mock()

    fake.get = AsyncMock(
        return_value=SimpleNamespace(
            github_access_token_encrypted="synthetic-ciphertext",  # noqa: S106
        )
    )

    fake.scalar = AsyncMock(return_value=repository)
    fake.scalars = AsyncMock(return_value=[])
    fake.commit = AsyncMock()
    fake.add = Mock()

    return fake


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Mock:
    fake = Mock()

    fake.get_user = AsyncMock(return_value={"login": OWNER})

    fake.get_repository = AsyncMock(
        return_value={
            "id": 100,
            "full_name": FULL_NAME,
            "owner": {
                "login": OWNER,
                "type": "User",
            },
        }
    )

    fake.list_pull_requests = AsyncMock(return_value=[])
    fake.get_changed_files = AsyncMock(return_value=[])

    monkeypatch.setattr(
        pull_requests,
        "GitHubClient",
        Mock(return_value=fake),
    )

    monkeypatch.setattr(
        pull_requests,
        "decrypt_secret",
        Mock(return_value="synthetic-credential"),
    )

    monkeypatch.setattr(
        pull_requests,
        "get_settings",
        lambda: SimpleNamespace(
            jwt_secret=SimpleNamespace(get_secret_value=lambda: "synthetic-key"),
            max_review_size_kb=512,
        ),
    )

    return fake


def invoke_endpoint(
    endpoint: str,
    session: Mock,
    owner: str = OWNER,
) -> Any:
    if endpoint == "sync":
        return asyncio.run(
            pull_requests.sync_pull_requests(
                owner,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    if endpoint == "list":
        return asyncio.run(
            pull_requests.list_pull_requests(
                owner,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    if endpoint == "files":
        return asyncio.run(
            pull_requests.changed_files(
                owner,
                REPO,
                7,
                session=session,
                user=CURRENT_USER,
            )
        )

    raise ValueError(f"Unknown endpoint: {endpoint}")


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "user_row",
    [
        None,
        SimpleNamespace(github_access_token_encrypted=None),
        SimpleNamespace(github_access_token_encrypted=""),
    ],
)
def test_endpoints_require_oauth(
    session: Mock,
    github: Mock,
    endpoint: str,
    user_row: Any,
) -> None:
    session.get.return_value = user_row

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 401
    assert exc.value.detail == ("GitHub OAuth connection required")

    session.get.assert_awaited_once_with(
        User,
        USER_ID,
    )

    session.scalar.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_endpoints_require_synchronized_repository(
    session: Mock,
    github: Mock,
    endpoint: str,
) -> None:
    session.scalar.return_value = None

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 404
    assert exc.value.detail == ("Personal repository is not synchronized")

    github.get_user.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_endpoints_reject_foreign_owner(
    session: Mock,
    github: Mock,
    endpoint: str,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(
            endpoint,
            session,
            owner="foreign-synthetic-owner",
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == ("Organization repositories are not allowed")

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_endpoints_scope_repository_query(
    session: Mock,
    github: Mock,
    repository: Repository,
    endpoint: str,
) -> None:
    if endpoint == "files":
        session.scalar.side_effect = [
            repository,
            persisted_pr(),
        ]

    invoke_endpoint(endpoint, session)

    statement = session.scalar.await_args_list[0].args[0]
    params = statement.compile().params

    assert USER_ID in params.values()
    assert FULL_NAME in params.values()
    assert "owner_id" in str(statement)
    assert "full_name" in str(statement)


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_endpoints_accept_case_insensitive_owner(
    session: Mock,
    github: Mock,
    repository: Repository,
    endpoint: str,
) -> None:
    github.get_user.return_value = {"login": OWNER.upper()}

    if endpoint == "files":
        session.scalar.side_effect = [
            repository,
            persisted_pr(),
        ]

    invoke_endpoint(endpoint, session)

    github.get_user.assert_awaited_once()


def test_sync_empty_pull_request_list(
    session: Mock,
    github: Mock,
) -> None:
    result = invoke_endpoint("sync", session)

    assert result == {
        "created": 0,
        "updated": 0,
        "count": 0,
    }

    github.list_pull_requests.assert_awaited_once_with(
        OWNER,
        REPO,
        "open",
        1,
    )

    session.add.assert_not_called()
    session.commit.assert_awaited_once()


def test_sync_creates_pull_request(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    github.list_pull_requests.return_value = [github_pr()]

    session.scalar.side_effect = [
        repository,
        None,
    ]

    session.scalars.return_value = [persisted_pr()]

    result = invoke_endpoint("sync", session)

    assert result == {
        "created": 1,
        "updated": 0,
        "count": 1,
    }

    session.add.assert_called_once()

    created = session.add.call_args.args[0]

    assert isinstance(created, PullRequest)
    assert created.repository_id == REPOSITORY_ID
    assert created.github_number == 7
    assert created.title == "Calculator update"
    assert created.head_sha == HEAD_SHA
    assert created.base_sha == BASE_SHA
    assert created.head_ref == "feature/calculator"
    assert created.base_ref == "main"
    assert created.state == "open"

    session.commit.assert_awaited_once()


def test_sync_updates_existing_pull_request(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    existing = persisted_pr()

    item = github_pr(
        title="Updated calculator",
        state="closed",
    )

    item["head"] = {
        "sha": "c" * 40,
        "ref": "feature/updated",
    }

    item["base"] = {
        "sha": "d" * 40,
        "ref": "develop",
    }

    github.list_pull_requests.return_value = [item]

    session.scalar.side_effect = [
        repository,
        existing,
    ]

    session.scalars.return_value = [existing]

    result = invoke_endpoint("sync", session)

    assert result == {
        "created": 0,
        "updated": 1,
        "count": 1,
    }

    assert existing.title == "Updated calculator"
    assert existing.head_sha == "c" * 40
    assert existing.base_sha == "d" * 40
    assert existing.head_ref == "feature/updated"
    assert existing.base_ref == "develop"
    assert existing.state == "closed"

    session.add.assert_not_called()
    session.commit.assert_awaited_once()


def test_sync_creates_and_updates_pull_requests(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    existing = persisted_pr(number=8)

    github.list_pull_requests.return_value = [
        github_pr(number=7),
        github_pr(
            number=8,
            title="Updated existing PR",
        ),
    ]

    session.scalar.side_effect = [
        repository,
        None,
        existing,
    ]

    session.scalars.return_value = [
        persisted_pr(number=7),
        existing,
    ]

    result = invoke_endpoint("sync", session)

    assert result == {
        "created": 1,
        "updated": 1,
        "count": 2,
    }

    assert existing.title == "Updated existing PR"

    session.add.assert_called_once()
    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "state",
    ["open", "closed", "all"],
)
def test_sync_forwards_state_and_page(
    session: Mock,
    github: Mock,
    state: str,
) -> None:
    asyncio.run(
        pull_requests.sync_pull_requests(
            OWNER,
            REPO,
            state=state,
            page=3,
            session=session,
            user=CURRENT_USER,
        )
    )

    github.list_pull_requests.assert_awaited_once_with(
        OWNER,
        REPO,
        state,
        3,
    )


def test_sync_scopes_pull_request_lookup(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    github.list_pull_requests.return_value = [github_pr(number=42)]

    session.scalar.side_effect = [
        repository,
        None,
    ]

    invoke_endpoint("sync", session)

    statement = session.scalar.await_args_list[1].args[0]
    params = statement.compile().params

    assert REPOSITORY_ID in params.values()
    assert 42 in params.values()
    assert "repository_id" in str(statement)
    assert "github_number" in str(statement)


def test_sync_github_failure_does_not_persist(
    session: Mock,
    github: Mock,
) -> None:
    github.list_pull_requests.side_effect = HTTPException(
        status_code=503,
        detail="GitHub API error",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint("sync", session)

    assert exc.value.status_code == 503

    session.add.assert_not_called()
    session.commit.assert_not_awaited()
    session.scalars.assert_not_awaited()


def test_list_empty_pull_requests(
    session: Mock,
    github: Mock,
) -> None:
    result = invoke_endpoint("list", session)

    assert result == []

    session.scalars.assert_awaited_once()
    github.list_pull_requests.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_list_serializes_persisted_pull_requests(
    session: Mock,
    github: Mock,
) -> None:
    session.scalars.return_value = [persisted_pr()]

    result = invoke_endpoint("list", session)

    assert result == [
        {
            "id": str(PR_ID),
            "number": 7,
            "title": "Calculator update",
            "state": "open",
            "head_branch": "feature/calculator",
            "base_branch": "main",
            "repository_name": FULL_NAME,
        }
    ]

    github.list_pull_requests.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "state",
    ["open", "closed", "all"],
)
def test_list_query_state_filter(
    session: Mock,
    github: Mock,
    state: str,
) -> None:
    asyncio.run(
        pull_requests.list_pull_requests(
            OWNER,
            REPO,
            state=state,
            session=session,
            user=CURRENT_USER,
        )
    )

    statement = session.scalars.await_args.args[0]
    params = statement.compile().params

    assert REPOSITORY_ID in params.values()
    assert "ORDER BY" in str(statement)
    assert "DESC" in str(statement)

    if state == "all":
        assert set(params.values()) == {REPOSITORY_ID}
    else:
        assert state in params.values()


def test_changed_files_requires_synchronized_pr(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        None,
    ]

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint("files", session)

    assert exc.value.status_code == 404
    assert exc.value.detail == ("Pull request is not synchronized")

    github.get_changed_files.assert_not_awaited()


def test_changed_files_scopes_pull_request_lookup(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    invoke_endpoint("files", session)

    statement = session.scalar.await_args_list[1].args[0]
    params = statement.compile().params

    assert REPOSITORY_ID in params.values()
    assert 7 in params.values()
    assert "repository_id" in str(statement)
    assert "github_number" in str(statement)


def test_changed_files_empty_result(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    result = invoke_endpoint("files", session)

    assert result == []

    github.get_changed_files.assert_awaited_once_with(
        OWNER,
        REPO,
        7,
    )

    session.commit.assert_not_awaited()


def test_changed_files_parses_diff(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    github.get_changed_files.return_value = [
        {
            "filename": "src/calculator.py",
            "status": "modified",
            "additions": 1,
            "deletions": 1,
            "patch": ("@@ -1 +1 @@\n-return a - b\n+return a + b"),
        }
    ]

    result = invoke_endpoint("files", session)

    assert len(result) == 1

    changed = result[0]

    assert changed["path"] == "src/calculator.py"
    assert changed["status"] == "modified"
    assert changed["language"] == "python"
    assert changed["truncated"] is False

    lines = changed["lines"]

    assert len(lines) == 2

    assert lines[0].kind == "removed"
    assert lines[0].old_line == 1
    assert lines[0].new_line is None
    assert lines[0].content == "return a - b"

    assert lines[1].kind == "added"
    assert lines[1].old_line is None
    assert lines[1].new_line == 1
    assert lines[1].content == "return a + b"


def test_changed_files_skips_missing_patch(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    github.get_changed_files.return_value = [
        {
            "filename": "assets/image.png",
            "status": "modified",
        }
    ]

    result = invoke_endpoint("files", session)

    assert result == []


def test_changed_files_maps_size_limit_to_413(
    session: Mock,
    github: Mock,
    repository: Repository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    ingestion = Mock(side_effect=ReviewSizeLimitError("Synthetic review size limit exceeded"))

    monkeypatch.setattr(
        pull_requests,
        "ingest_github_files",
        ingestion,
    )

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint("files", session)

    assert exc.value.status_code == 413
    assert exc.value.detail == ("Synthetic review size limit exceeded")

    ingestion.assert_called_once_with(
        [],
        max_size_kb=512,
    )

    session.commit.assert_not_awaited()


def test_changed_files_propagates_github_error(
    session: Mock,
    github: Mock,
    repository: Repository,
) -> None:
    session.scalar.side_effect = [
        repository,
        persisted_pr(),
    ]

    github.get_changed_files.side_effect = HTTPException(
        status_code=503,
        detail="GitHub API error",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint("files", session)

    assert exc.value.status_code == 503
    assert exc.value.detail == "GitHub API error"

    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list"],
)
@pytest.mark.parametrize(
    "state",
    ["", "invalid", "merged", "OPEN", " "],
)
def test_pr_endpoints_reject_invalid_state(
    session: Mock,
    github: Mock,
    endpoint: str,
    state: str,
) -> None:
    handler = (
        pull_requests.sync_pull_requests if endpoint == "sync" else pull_requests.list_pull_requests
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            handler(
                OWNER,
                REPO,
                state=state,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 422
    assert exc.value.detail == ("Pull request state must be open, closed, or all")

    session.get.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.get_repository.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list"],
)
@pytest.mark.parametrize(
    "page",
    [0, -1, -100],
)
def test_pr_endpoints_reject_invalid_page(
    session: Mock,
    github: Mock,
    endpoint: str,
    page: int,
) -> None:
    handler = (
        pull_requests.sync_pull_requests if endpoint == "sync" else pull_requests.list_pull_requests
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            handler(
                OWNER,
                REPO,
                page=page,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 422
    assert exc.value.detail == ("Page must be greater than or equal to 1")

    session.get.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.get_repository.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "number",
    [0, -1, -100, True, False, "7", 7.5, None],
)
def test_changed_files_rejects_invalid_pr_number(
    session: Mock,
    github: Mock,
    number: Any,
) -> None:
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            pull_requests.changed_files(
                OWNER,
                REPO,
                number,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 422
    assert exc.value.detail == ("Invalid pull request number")

    session.get.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.get_repository.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "profile",
    [
        None,
        [],
        "invalid-profile",
        123,
        {},
        {"login": None},
        {"login": ""},
        {"login": "   "},
        {"login": 123},
        {"login": []},
    ],
)
def test_pr_endpoints_reject_invalid_github_profile(
    session: Mock,
    github: Mock,
    endpoint: str,
    profile: Any,
) -> None:
    github.get_user.return_value = profile

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 502
    assert exc.value.detail == ("Invalid GitHub user profile")

    github.get_repository.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "remote",
    [None, [], "invalid-repository", 123],
)
def test_pr_endpoints_reject_invalid_repository_response(
    session: Mock,
    github: Mock,
    endpoint: str,
    remote: Any,
) -> None:
    github.get_repository.return_value = remote

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 502
    assert exc.value.detail == ("Invalid GitHub repository response")

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "owner",
    [
        None,
        {},
        [],
        {"login": OWNER},
        {"login": OWNER, "type": "Organization"},
        {"login": "foreign-owner", "type": "User"},
        {"login": OWNER, "type": None},
        {"login": 123, "type": "User"},
    ],
)
def test_pr_endpoints_reject_invalid_repository_owner(
    session: Mock,
    github: Mock,
    endpoint: str,
    owner: Any,
) -> None:
    github.get_repository.return_value = {
        "id": 100,
        "full_name": FULL_NAME,
        "owner": owner,
    }

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 403
    assert exc.value.detail == ("Organization repositories are not allowed")

    github.get_repository.assert_awaited_once_with(
        OWNER,
        REPO,
    )

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "github_id",
    [None, True, False, "100", 100.0, 0, -1, 999],
)
def test_pr_endpoints_reject_repository_identity_mismatch(
    session: Mock,
    github: Mock,
    endpoint: str,
    github_id: Any,
) -> None:
    github.get_repository.return_value = {
        "id": github_id,
        "full_name": FULL_NAME,
        "owner": {
            "login": OWNER,
            "type": "User",
        },
    }

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 403
    assert exc.value.detail == ("GitHub repository identity mismatch")

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_pr_endpoints_reject_missing_repository_id(
    session: Mock,
    github: Mock,
    endpoint: str,
) -> None:
    github.get_repository.return_value = {
        "full_name": FULL_NAME,
        "owner": {
            "login": OWNER,
            "type": "User",
        },
    }

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 403
    assert exc.value.detail == ("GitHub repository identity mismatch")

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_pr_endpoints_accept_verified_repository(
    session: Mock,
    github: Mock,
    repository: Repository,
    endpoint: str,
) -> None:
    github.get_repository.return_value = {
        "id": repository.github_id,
        "full_name": FULL_NAME,
        "owner": {
            "login": OWNER.upper(),
            "type": "uSeR",
        },
    }

    if endpoint == "files":
        session.scalar.side_effect = [
            repository,
            persisted_pr(),
        ]

    invoke_endpoint(endpoint, session)

    github.get_user.assert_awaited_once()

    github.get_repository.assert_awaited_once_with(
        OWNER,
        REPO,
    )


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
@pytest.mark.parametrize(
    "status_code",
    [404, 429, 503],
)
def test_pr_endpoints_propagate_repository_lookup_failure(
    session: Mock,
    github: Mock,
    endpoint: str,
    status_code: int,
) -> None:
    github.get_repository.side_effect = HTTPException(
        status_code=status_code,
        detail="Synthetic GitHub repository lookup failure",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == status_code

    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_pr_endpoints_propagate_profile_lookup_failure(
    session: Mock,
    github: Mock,
    endpoint: str,
) -> None:
    github.get_user.side_effect = HTTPException(
        status_code=503,
        detail="Synthetic GitHub profile lookup failure",
    )

    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(endpoint, session)

    assert exc.value.status_code == 503

    github.get_repository.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "endpoint",
    ["sync", "list", "files"],
)
def test_pr_endpoints_reject_foreign_owner_before_repository_lookup(
    session: Mock,
    github: Mock,
    endpoint: str,
) -> None:
    with pytest.raises(HTTPException) as exc:
        invoke_endpoint(
            endpoint,
            session,
            owner="foreign-synthetic-owner",
        )

    assert exc.value.status_code == 403

    github.get_repository.assert_not_awaited()
    github.list_pull_requests.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()
    session.commit.assert_not_awaited()
