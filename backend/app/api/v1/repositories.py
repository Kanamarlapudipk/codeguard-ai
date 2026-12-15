import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import decrypt_secret, get_current_user
from app.core.config import get_settings
from app.db.session import get_session
from app.integrations.github import GitHubClient
from app.models import Repository, User

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.get("")
async def list_repositories(
    page: int = 1,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    user_row = await session.get(User, uuid.UUID(user["id"]))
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
    page: int = 1,
    per_page: int = 100,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    user_row = await session.get(User, uuid.UUID(user["id"]))
    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(status_code=401, detail="GitHub OAuth connection required")
    secret = get_settings().jwt_secret.get_secret_value()
    token = decrypt_secret(user_row.github_access_token_encrypted, secret)
    github = GitHubClient(token)
    profile = await github.get_user()
    login = str(profile["login"])
    repositories: list[dict[str, Any]] = []
    page_number = page
    while True:
        batch = await github.list_repositories(page=page_number, per_page=per_page)
        repositories.extend(batch)
        if len(batch) < per_page:
            break
        page_number += 1
    personal = [
        item
        for item in repositories
        if str(item.get("owner", {}).get("login", "")).lower() == login.lower()
        and str(item.get("owner", {}).get("type", "")).lower() == "user"
    ]
    synced = 0
    for item in personal:
        github_id = int(item["id"])
        existing = await session.scalar(
            select(Repository).where(
                Repository.owner_id == uuid.UUID(user["id"]),
                Repository.github_id == github_id,
            )
        )
        if existing is None:
            existing = Repository(
                owner_id=uuid.UUID(user["id"]),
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
    user_row = await session.get(User, uuid.UUID(user["id"]))
    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(status_code=401, detail="GitHub OAuth connection required")
    secret = get_settings().jwt_secret.get_secret_value()
    token = decrypt_secret(user_row.github_access_token_encrypted, secret)
    persisted = await session.scalar(
        select(Repository).where(
            Repository.owner_id == uuid.UUID(user["id"]),
            Repository.full_name == f"{owner}/{repo}",
        )
    )
    if persisted is None:
        raise HTTPException(status_code=404, detail="Personal repository is not synchronized")
    github = GitHubClient(token)
    profile = await github.get_user()
    if owner.lower() != str(profile["login"]).lower():
        raise HTTPException(status_code=403, detail="Organization repositories are not allowed")
    return await github.get_repository(owner, repo)
