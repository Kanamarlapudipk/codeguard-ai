from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.api.v1 import repositories
from app.models import Repository, User

USER_ID = uuid.UUID("10000000-0000-4000-8000-000000000001")
REPOSITORY_ID = uuid.UUID("10000000-0000-4000-8000-000000000002")

OWNER = "synthetic-owner"
REPO = "calculator"
FULL_NAME = f"{OWNER}/{REPO}"

CURRENT_USER = {"id": str(USER_ID)}


def github_repository(
    github_id: int = 100,
    owner: str = OWNER,
    name: str = REPO,
    owner_type: str = "User",
    default_branch: str | None = "main",
    private: bool = False,
) -> dict[str, Any]:
    return {
        "id": github_id,
        "full_name": f"{owner}/{name}",
        "owner": {
            "login": owner,
            "type": owner_type,
        },
        "default_branch": default_branch,
        "private": private,
    }


def persisted_repository(
    github_id: int = 100,
    full_name: str = FULL_NAME,
    default_branch: str = "main",
    private: bool = False,
) -> Repository:
    return Repository(
        id=REPOSITORY_ID,
        owner_id=USER_ID,
        github_id=github_id,
        full_name=full_name,
        default_branch=default_branch,
        private=private,
    )


@pytest.fixture
def session() -> Mock:
    fake = Mock()

    fake.get = AsyncMock(
        return_value=SimpleNamespace(
            github_access_token_encrypted="synthetic-ciphertext",  # noqa: S106
        )
    )

    fake.scalar = AsyncMock(return_value=None)
    fake.scalars = AsyncMock(return_value=[])
    fake.commit = AsyncMock()
    fake.add = Mock()

    return fake


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Mock:
    fake = Mock()

    fake.get_user = AsyncMock(return_value={"login": OWNER})

    fake.list_repositories = AsyncMock(return_value=[])
    fake.get_repository = AsyncMock(return_value=github_repository())

    monkeypatch.setattr(
        repositories,
        "GitHubClient",
        Mock(return_value=fake),
    )

    monkeypatch.setattr(
        repositories,
        "decrypt_secret",
        Mock(return_value="synthetic-credential"),
    )

    monkeypatch.setattr(
        repositories,
        "get_settings",
        lambda: SimpleNamespace(
            jwt_secret=SimpleNamespace(get_secret_value=lambda: "synthetic-key")
        ),
    )

    return fake


@pytest.mark.parametrize(
    "user_row",
    [
        None,
        SimpleNamespace(github_access_token_encrypted=None),
        SimpleNamespace(github_access_token_encrypted=""),
    ],
)
def test_list_repositories_without_oauth(
    session: Mock,
    user_row: Any,
) -> None:
    session.get.return_value = user_row

    result = asyncio.run(
        repositories.list_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == []

    session.get.assert_awaited_once_with(
        User,
        USER_ID,
    )

    session.scalars.assert_not_awaited()


def test_list_repositories_empty(
    session: Mock,
) -> None:
    result = asyncio.run(
        repositories.list_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == []
    session.scalars.assert_awaited_once()


def test_list_repositories_serializes_persisted_rows(
    session: Mock,
) -> None:
    first = persisted_repository()

    second = Repository(
        id=uuid.uuid4(),
        owner_id=USER_ID,
        github_id=200,
        full_name=f"{OWNER}/private-project",
        default_branch="develop",
        private=True,
    )

    session.scalars.return_value = [
        first,
        second,
    ]

    result = asyncio.run(
        repositories.list_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == [
        {
            "id": str(first.id),
            "github_id": 100,
            "full_name": FULL_NAME,
            "default_branch": "main",
            "private": False,
        },
        {
            "id": str(second.id),
            "github_id": 200,
            "full_name": f"{OWNER}/private-project",
            "default_branch": "develop",
            "private": True,
        },
    ]

    session.scalars.assert_awaited_once()
    session.commit.assert_not_awaited()


def test_list_repositories_query_is_owner_scoped(
    session: Mock,
) -> None:
    asyncio.run(
        repositories.list_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    statement = session.scalars.await_args.args[0]
    compiled = statement.compile()

    assert USER_ID in compiled.params.values()
    assert "owner_id" in str(statement)
    assert "ORDER BY" in str(statement)
    assert "full_name" in str(statement)


@pytest.mark.parametrize(
    "user_row",
    [
        None,
        SimpleNamespace(github_access_token_encrypted=None),
        SimpleNamespace(github_access_token_encrypted=""),
    ],
)
def test_sync_requires_oauth(
    session: Mock,
    github: Mock,
    user_row: Any,
) -> None:
    session.get.return_value = user_row

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == ("GitHub OAuth connection required")

    github.get_user.assert_not_awaited()
    github.list_repositories.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_sync_empty_github_repository_list(
    session: Mock,
    github: Mock,
) -> None:
    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == {
        "github_login": OWNER,
        "personal_repository_count": 0,
        "created": 0,
        "updated": 0,
    }

    github.list_repositories.assert_awaited_once_with(
        page=1,
        per_page=100,
    )

    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_awaited_once()


def test_sync_creates_personal_repository(
    session: Mock,
    github: Mock,
) -> None:
    github.list_repositories.return_value = [github_repository()]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == {
        "github_login": OWNER,
        "personal_repository_count": 1,
        "created": 1,
        "updated": 0,
    }

    session.add.assert_called_once()

    created = session.add.call_args.args[0]

    assert isinstance(created, Repository)
    assert created.owner_id == USER_ID
    assert created.github_id == 100
    assert created.full_name == FULL_NAME
    assert created.default_branch == "main"
    assert created.private is False

    session.commit.assert_awaited_once()


def test_sync_updates_existing_repository(
    session: Mock,
    github: Mock,
) -> None:
    existing = persisted_repository(full_name=f"{OWNER}/old-name")

    session.scalar.return_value = existing

    github.list_repositories.return_value = [
        github_repository(
            name="renamed-calculator",
            default_branch="develop",
            private=True,
        )
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == {
        "github_login": OWNER,
        "personal_repository_count": 1,
        "created": 0,
        "updated": 1,
    }

    assert existing.full_name == (f"{OWNER}/renamed-calculator")
    assert existing.default_branch == "develop"
    assert existing.private is True

    session.add.assert_not_called()
    session.commit.assert_awaited_once()


def test_sync_creates_and_updates_in_same_request(
    session: Mock,
    github: Mock,
) -> None:
    existing = persisted_repository(
        github_id=200,
        full_name=f"{OWNER}/old-project",
    )

    session.scalar.side_effect = [
        None,
        existing,
    ]

    github.list_repositories.return_value = [
        github_repository(github_id=100),
        github_repository(
            github_id=200,
            name="updated-project",
        ),
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == 2
    assert result["created"] == 1
    assert result["updated"] == 1

    assert existing.full_name == (f"{OWNER}/updated-project")

    session.add.assert_called_once()
    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "default_branch",
    [None, ""],
)
def test_sync_uses_default_branch_fallback(
    session: Mock,
    github: Mock,
    default_branch: str | None,
) -> None:
    github.list_repositories.return_value = [github_repository(default_branch=default_branch)]

    asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    created = session.add.call_args.args[0]

    assert created.default_branch == "main"


def test_sync_missing_optional_fields(
    session: Mock,
    github: Mock,
) -> None:
    item = github_repository()

    item.pop("default_branch")
    item.pop("private")

    github.list_repositories.return_value = [item]

    asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    created = session.add.call_args.args[0]

    assert created.default_branch == "main"
    assert created.private is False


def test_sync_update_uses_default_branch_fallback(
    session: Mock,
    github: Mock,
) -> None:
    existing = persisted_repository(
        default_branch="develop",
        private=True,
    )

    session.scalar.return_value = existing

    item = github_repository()
    item.pop("default_branch")
    item.pop("private")

    github.list_repositories.return_value = [item]

    asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert existing.default_branch == "main"
    assert existing.private is False


def test_sync_filters_foreign_and_organization_repositories(
    session: Mock,
    github: Mock,
) -> None:
    github.list_repositories.return_value = [
        github_repository(
            github_id=100,
        ),
        github_repository(
            github_id=200,
            owner="synthetic-organization",
            owner_type="Organization",
        ),
        github_repository(
            github_id=300,
            owner="another-synthetic-user",
        ),
        github_repository(
            github_id=400,
            owner=OWNER,
            owner_type="Organization",
        ),
        {
            "id": 500,
            "full_name": "unknown/repository",
        },
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == 1
    assert result["created"] == 1
    assert result["updated"] == 0

    session.scalar.assert_awaited_once()
    session.add.assert_called_once()

    created = session.add.call_args.args[0]

    assert created.github_id == 100
    assert created.full_name == FULL_NAME


def test_sync_owner_matching_is_case_insensitive(
    session: Mock,
    github: Mock,
) -> None:
    github.get_user.return_value = {"login": OWNER.upper()}

    github.list_repositories.return_value = [
        github_repository(
            owner=OWNER,
            owner_type="uSeR",
        )
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["github_login"] == OWNER.upper()
    assert result["personal_repository_count"] == 1
    assert result["created"] == 1


@pytest.mark.parametrize(
    ("batch_sizes", "expected_pages"),
    [
        ([0], [1]),
        ([1], [1]),
        ([2, 0], [1, 2]),
        ([2, 1], [1, 2]),
        ([2, 2, 0], [1, 2, 3]),
        ([2, 2, 1], [1, 2, 3]),
    ],
)
def test_sync_paginates_all_repository_batches(
    session: Mock,
    github: Mock,
    batch_sizes: list[int],
    expected_pages: list[int],
) -> None:
    batches: list[list[dict[str, Any]]] = []
    next_id = 100

    for batch_size in batch_sizes:
        batch = []

        for _ in range(batch_size):
            batch.append(
                github_repository(
                    github_id=next_id,
                    name=f"project-{next_id}",
                )
            )
            next_id += 1

        batches.append(batch)

    github.list_repositories.side_effect = batches

    result = asyncio.run(
        repositories.sync_repositories(
            page=1,
            per_page=2,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == sum(batch_sizes)

    assert result["created"] == sum(batch_sizes)

    actual_pages = [call.kwargs["page"] for call in github.list_repositories.await_args_list]

    assert actual_pages == expected_pages

    assert all(call.kwargs["per_page"] == 2 for call in github.list_repositories.await_args_list)

    assert session.add.call_count == sum(batch_sizes)

    session.commit.assert_awaited_once()


def test_sync_respects_requested_starting_page(
    session: Mock,
    github: Mock,
) -> None:
    asyncio.run(
        repositories.sync_repositories(
            page=4,
            per_page=20,
            session=session,
            user=CURRENT_USER,
        )
    )

    github.list_repositories.assert_awaited_once_with(
        page=4,
        per_page=20,
    )


def test_sync_query_is_scoped_by_owner_and_github_id(
    session: Mock,
    github: Mock,
) -> None:
    github.list_repositories.return_value = [github_repository(github_id=12345)]

    asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    statement = session.scalar.await_args.args[0]
    compiled = statement.compile()

    assert USER_ID in compiled.params.values()
    assert 12345 in compiled.params.values()
    assert "owner_id" in str(statement)
    assert "github_id" in str(statement)


def test_sync_github_profile_failure(
    session: Mock,
    github: Mock,
) -> None:
    github.get_user.side_effect = HTTPException(
        status_code=401,
        detail="GitHub authentication required",
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 401

    github.list_repositories.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_sync_second_page_failure_does_not_persist_partial_data(
    session: Mock,
    github: Mock,
) -> None:
    github.list_repositories.side_effect = [
        [
            github_repository(github_id=100),
            github_repository(github_id=200),
        ],
        HTTPException(
            status_code=503,
            detail="GitHub API error",
        ),
    ]

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                per_page=2,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 503

    assert github.list_repositories.await_count == 2

    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "user_row",
    [
        None,
        SimpleNamespace(github_access_token_encrypted=None),
        SimpleNamespace(github_access_token_encrypted=""),
    ],
)
def test_repository_detail_requires_oauth(
    session: Mock,
    github: Mock,
    user_row: Any,
) -> None:
    session.get.return_value = user_row

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == ("GitHub OAuth connection required")

    session.scalar.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.get_repository.assert_not_awaited()


def test_repository_detail_requires_synchronized_repository(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = None

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 404
    assert exc.value.detail == ("Personal repository is not synchronized")

    github.get_user.assert_not_awaited()
    github.get_repository.assert_not_awaited()


def test_repository_detail_rejects_foreign_owner(
    session: Mock,
    github: Mock,
) -> None:
    foreign_owner = "another-synthetic-user"

    session.scalar.return_value = persisted_repository(full_name=f"{foreign_owner}/{REPO}")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                foreign_owner,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == ("Organization repositories are not allowed")

    github.get_user.assert_awaited_once()
    github.get_repository.assert_not_awaited()


def test_repository_detail_success(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository()

    expected = github_repository()

    github.get_repository.return_value = expected

    result = asyncio.run(
        repositories.get_repository(
            OWNER,
            REPO,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == expected

    github.get_user.assert_awaited_once()

    github.get_repository.assert_awaited_once_with(
        OWNER,
        REPO,
    )

    session.commit.assert_not_awaited()


def test_repository_detail_owner_matching_is_case_insensitive(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository()

    github.get_user.return_value = {"login": OWNER.upper()}

    result = asyncio.run(
        repositories.get_repository(
            OWNER,
            REPO,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == github_repository()

    github.get_repository.assert_awaited_once_with(
        OWNER,
        REPO,
    )


def test_repository_detail_query_is_owner_scoped(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository()

    asyncio.run(
        repositories.get_repository(
            OWNER,
            REPO,
            session=session,
            user=CURRENT_USER,
        )
    )

    statement = session.scalar.await_args.args[0]
    compiled = statement.compile()

    assert USER_ID in compiled.params.values()
    assert FULL_NAME in compiled.params.values()
    assert "owner_id" in str(statement)
    assert "full_name" in str(statement)


def test_repository_detail_propagates_github_failure(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository()

    github.get_repository.side_effect = HTTPException(
        status_code=404,
        detail="GitHub API error",
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 404
    assert exc.value.detail == "GitHub API error"

    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    ("page", "per_page"),
    [
        (0, 100),
        (-1, 100),
        (1, 0),
        (1, -1),
        (1, 101),
        (1, 1000),
    ],
)
def test_sync_rejects_invalid_pagination(
    session: Mock,
    github: Mock,
    page: int,
    per_page: int,
) -> None:
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                page=page,
                per_page=per_page,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 422

    session.get.assert_not_awaited()
    github.get_user.assert_not_awaited()
    github.list_repositories.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    ("page", "per_page"),
    [
        (1, 1),
        (1, 100),
        (10, 50),
    ],
)
def test_sync_accepts_valid_pagination(
    session: Mock,
    github: Mock,
    page: int,
    per_page: int,
) -> None:
    result = asyncio.run(
        repositories.sync_repositories(
            page=page,
            per_page=per_page,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == 0

    github.list_repositories.assert_awaited_once_with(
        page=page,
        per_page=per_page,
    )


def test_sync_rejects_page_limit_exhaustion(
    session: Mock,
    github: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        repositories,
        "MAX_REPOSITORY_SYNC_PAGES",
        3,
    )

    github.list_repositories.side_effect = [
        [github_repository(github_id=100)],
        [github_repository(github_id=200)],
        [github_repository(github_id=300)],
    ]

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                page=1,
                per_page=1,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 422
    assert exc.value.detail == ("Repository synchronization page limit exceeded")

    assert github.list_repositories.await_count == 3

    assert [call.kwargs["page"] for call in github.list_repositories.await_args_list] == [1, 2, 3]

    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_sync_accepts_final_page_within_limit(
    session: Mock,
    github: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        repositories,
        "MAX_REPOSITORY_SYNC_PAGES",
        3,
    )

    github.list_repositories.side_effect = [
        [github_repository(github_id=100)],
        [github_repository(github_id=200)],
        [],
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            page=1,
            per_page=1,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == 2
    assert result["created"] == 2
    assert result["updated"] == 0

    assert github.list_repositories.await_count == 3
    assert session.add.call_count == 2

    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "profile",
    [
        {},
        {"login": None},
        {"login": ""},
        {"login": "   "},
        {"login": 123},
        {"login": []},
    ],
)
def test_sync_rejects_invalid_github_profile(
    session: Mock,
    github: Mock,
    profile: dict[str, Any],
) -> None:
    github.get_user.return_value = profile

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.sync_repositories(
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == "Invalid GitHub user profile"

    github.list_repositories.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "owner",
    [
        None,
        "",
        [],
        123,
        {},
        {"login": OWNER},
        {"type": "User"},
        {"login": None, "type": "User"},
        {"login": 123, "type": "User"},
        {"login": OWNER, "type": None},
        {"login": OWNER, "type": 123},
        {"login": OWNER, "type": "Organization"},
        {"login": "foreign-owner", "type": "User"},
    ],
)
def test_personal_repository_rejects_invalid_owner(
    owner: Any,
) -> None:
    item = github_repository()
    item["owner"] = owner

    assert (
        repositories.is_personal_repository(
            item,
            OWNER,
        )
        is False
    )


@pytest.mark.parametrize(
    "login",
    ["", " ", "   "],
)
def test_personal_repository_rejects_blank_login(
    login: str,
) -> None:
    assert (
        repositories.is_personal_repository(
            github_repository(),
            login,
        )
        is False
    )


def test_personal_repository_accepts_valid_owner() -> None:
    assert (
        repositories.is_personal_repository(
            github_repository(),
            OWNER,
        )
        is True
    )


def test_personal_repository_accepts_case_insensitive_owner() -> None:
    item = github_repository(
        owner=OWNER.upper(),
        owner_type="uSeR",
    )

    assert (
        repositories.is_personal_repository(
            item,
            OWNER,
        )
        is True
    )


def test_sync_skips_malformed_repository_owners(
    session: Mock,
    github: Mock,
) -> None:
    invalid_one = github_repository(github_id=200)
    invalid_one["owner"] = None

    invalid_two = github_repository(github_id=300)
    invalid_two["owner"] = []

    invalid_three = github_repository(github_id=400)
    invalid_three["owner"] = {
        "login": OWNER,
        "type": 123,
    }

    github.list_repositories.return_value = [
        github_repository(github_id=100),
        invalid_one,
        invalid_two,
        invalid_three,
    ]

    result = asyncio.run(
        repositories.sync_repositories(
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result["personal_repository_count"] == 1
    assert result["created"] == 1

    session.add.assert_called_once()

    created = session.add.call_args.args[0]

    assert created.github_id == 100

    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "profile",
    [
        {},
        {"login": None},
        {"login": ""},
        {"login": "   "},
        {"login": 123},
    ],
)
def test_repository_detail_rejects_invalid_profile(
    session: Mock,
    github: Mock,
    profile: dict[str, Any],
) -> None:
    session.scalar.return_value = persisted_repository()

    github.get_user.return_value = profile

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == "Invalid GitHub user profile"

    github.get_repository.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "owner",
    [
        None,
        {},
        [],
        {"login": OWNER, "type": "Organization"},
        {"login": "foreign-owner", "type": "User"},
        {"login": OWNER, "type": None},
    ],
)
def test_repository_detail_rejects_invalid_returned_owner(
    session: Mock,
    github: Mock,
    owner: Any,
) -> None:
    session.scalar.return_value = persisted_repository()

    item = github_repository()
    item["owner"] = owner

    github.get_repository.return_value = item

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == ("Organization repositories are not allowed")

    github.get_repository.assert_awaited_once_with(
        OWNER,
        REPO,
    )

    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "github_id",
    [
        None,
        True,
        False,
        "100",
        100.0,
        0,
        -1,
        999,
    ],
)
def test_repository_detail_rejects_identity_mismatch(
    session: Mock,
    github: Mock,
    github_id: Any,
) -> None:
    session.scalar.return_value = persisted_repository(github_id=100)

    item = github_repository()
    item["id"] = github_id

    github.get_repository.return_value = item

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == ("GitHub repository identity mismatch")

    session.commit.assert_not_awaited()


def test_repository_detail_rejects_missing_github_id(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository()

    item = github_repository()
    item.pop("id")

    github.get_repository.return_value = item

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            repositories.get_repository(
                OWNER,
                REPO,
                session=session,
                user=CURRENT_USER,
            )
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == ("GitHub repository identity mismatch")


def test_repository_detail_accepts_matching_identity(
    session: Mock,
    github: Mock,
) -> None:
    session.scalar.return_value = persisted_repository(github_id=12345)

    expected = github_repository(
        github_id=12345,
        owner_type="User",
    )

    github.get_repository.return_value = expected

    result = asyncio.run(
        repositories.get_repository(
            OWNER,
            REPO,
            session=session,
            user=CURRENT_USER,
        )
    )

    assert result == expected
    assert result["id"] == 12345

    session.commit.assert_not_awaited()
