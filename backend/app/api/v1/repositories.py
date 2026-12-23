import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import decrypt_secret, get_current_user
from app.core.config import get_settings
from app.db.session import get_session
from app.integrations.github import GitHubClient
from app.models import Repository, User

router = APIRouter(prefix="/repositories", tags=["repositories"])

MAX_REPOSITORY_SYNC_PAGES = 100


def validate_pagination(
    page: int,
    per_page: int,
) -> None:
    if page < 1:
        raise HTTPException(
            status_code=422,
            detail="Page must be greater than or equal to 1",
        )

    if not 1 <= per_page <= 100:
        raise HTTPException(
            status_code=422,
            detail="Per page must be between 1 and 100",
        )


def is_personal_repository(
    repository: dict[str, Any],
    login: str,
) -> bool:
    owner = repository.get("owner")

    if not isinstance(owner, dict):
        return False

    owner_login = owner.get("login")
    owner_type = owner.get("type")

    return (
        isinstance(owner_login, str)
        and isinstance(owner_type, str)
        and bool(login.strip())
        and owner_login.lower() == login.lower()
        and owner_type.lower() == "user"
    )


@router.get("")
async def list_repositories(
    page: int = 1,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    user_row = await session.get(
        User,
        uuid.UUID(user["id"]),
    )

    if user_row is None or not user_row.github_access_token_encrypted:
        return []

    persisted = await session.scalars(
        select(Repository)
        .where(Repository.owner_id == uuid.UUID(user["id"]))
        .order_by(Repository.full_name)
    )

    return [
        {
            "id": str(repository.id),
            "github_id": repository.github_id,
            "full_name": repository.full_name,
            "default_branch": repository.default_branch,
            "private": repository.private,
        }
        for repository in persisted
    ]


@router.post("/sync")
async def sync_repositories(
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 100,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    validate_pagination(page, per_page)

    user_id = uuid.UUID(user["id"])

    user_row = await session.get(User, user_id)

    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(
            status_code=401,
            detail="GitHub OAuth connection required",
        )

    secret = get_settings().jwt_secret.get_secret_value()

    token = decrypt_secret(
        user_row.github_access_token_encrypted,
        secret,
    )

    github = GitHubClient(token)

    profile = await github.get_user()
    login = profile.get("login")

    if not isinstance(login, str) or not login.strip():
        raise HTTPException(
            status_code=502,
            detail="Invalid GitHub user profile",
        )

    repositories: list[dict[str, Any]] = []
    page_number = page

    for _ in range(MAX_REPOSITORY_SYNC_PAGES):
        batch = await github.list_repositories(
            page=page_number,
            per_page=per_page,
        )

        repositories.extend(batch)

        if len(batch) < per_page:
            break

        page_number += 1
    else:
        raise HTTPException(
            status_code=422,
            detail="Repository synchronization page limit exceeded",
        )

    personal = [item for item in repositories if is_personal_repository(item, login)]

    synced = 0

    for item in personal:
        github_id = int(item["id"])

        existing = await session.scalar(
            select(Repository).where(
                Repository.owner_id == user_id,
                Repository.github_id == github_id,
            )
        )

        if existing is None:
            existing = Repository(
                owner_id=user_id,
                github_id=github_id,
                full_name=str(item["full_name"]),
                default_branch=str(item.get("default_branch") or "main"),
                private=bool(item.get("private", False)),
            )

            session.add(existing)
            synced += 1

        else:
            existing.full_name = str(item["full_name"])

            existing.default_branch = str(item.get("default_branch") or "main")

            existing.private = bool(item.get("private", False))

    await session.commit()

    return {
        "github_login": login,
        "personal_repository_count": len(personal),
        "created": synced,
        "updated": len(personal) - synced,
    }


@router.get("/{owner}/{repo}")
async def get_repository(
    owner: str,
    repo: str,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    user_id = uuid.UUID(user["id"])

    user_row = await session.get(User, user_id)

    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(
            status_code=401,
            detail="GitHub OAuth connection required",
        )

    secret = get_settings().jwt_secret.get_secret_value()

    token = decrypt_secret(
        user_row.github_access_token_encrypted,
        secret,
    )

    persisted = await session.scalar(
        select(Repository).where(
            Repository.owner_id == user_id,
            Repository.full_name == f"{owner}/{repo}",
        )
    )

    if persisted is None:
        raise HTTPException(
            status_code=404,
            detail="Personal repository is not synchronized",
        )

    github = GitHubClient(token)

    profile = await github.get_user()
    login = profile.get("login")

    if not isinstance(login, str) or not login.strip():
        raise HTTPException(
            status_code=502,
            detail="Invalid GitHub user profile",
        )

    if owner.lower() != login.lower():
        raise HTTPException(
            status_code=403,
            detail="Organization repositories are not allowed",
        )

    repository = await github.get_repository(owner, repo)

    if not is_personal_repository(repository, login):
        raise HTTPException(
            status_code=403,
            detail="Organization repositories are not allowed",
        )

    github_id = repository.get("id")

    if (
        isinstance(github_id, bool)
        or not isinstance(github_id, int)
        or github_id != persisted.github_id
    ):
        raise HTTPException(
            status_code=403,
            detail="GitHub repository identity mismatch",
        )

    return repository
