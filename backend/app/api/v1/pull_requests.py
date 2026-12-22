import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.limits import ReviewSizeLimitError
from app.auth import decrypt_secret, get_current_user
from app.core.config import get_settings
from app.db.session import get_session
from app.integrations.github import GitHubClient
from app.models import PullRequest, Repository, User
from app.services.ingestion import ingest_github_files

router = APIRouter(prefix="/pull-requests", tags=["pull requests"])


@router.post("/{owner}/{repo}/sync")
async def sync_pull_requests(
    owner: str,
    repo: str,
    state: str = "open",
    page: int = 1,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    user_row = await session.get(User, uuid.UUID(user["id"]))
    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(status_code=401, detail="GitHub OAuth connection required")
    repository = await session.scalar(
        select(Repository).where(
            Repository.owner_id == uuid.UUID(user["id"]),
            Repository.full_name == f"{owner}/{repo}",
        )
    )
    if repository is None:
        raise HTTPException(status_code=404, detail="Personal repository is not synchronized")
    token = decrypt_secret(
        user_row.github_access_token_encrypted,
        get_settings().jwt_secret.get_secret_value(),
    )
    github = GitHubClient(token)
    profile = await github.get_user()
    if owner.lower() != str(profile["login"]).lower():
        raise HTTPException(status_code=403, detail="Organization repositories are not allowed")
    pr_items = await github.list_pull_requests(owner, repo, state, page)
    synced = 0
    for item in pr_items:
        number = int(item["number"])
        existing = await session.scalar(
            select(PullRequest).where(
                PullRequest.repository_id == repository.id,
                PullRequest.github_number == number,
            )
        )
        if existing is None:
            existing = PullRequest(
                repository_id=repository.id,
                github_number=number,
                title=str(item["title"]),
                head_sha=str(item["head"]["sha"]),
                base_sha=str(item["base"]["sha"]),
                head_ref=str(item["head"]["ref"]),
                base_ref=str(item["base"]["ref"]),
                state=str(item["state"]),
            )
            session.add(existing)
            synced += 1
        else:
            existing.title = str(item["title"])
            existing.head_sha = str(item["head"]["sha"])
            existing.base_sha = str(item["base"]["sha"])
            existing.head_ref = str(item["head"]["ref"])
            existing.base_ref = str(item["base"]["ref"])
            existing.state = str(item["state"])
    await session.commit()
    persisted = await session.scalars(
        select(PullRequest)
        .where(PullRequest.repository_id == repository.id)
        .order_by(PullRequest.github_number.desc())
    )
    return {
        "created": synced,
        "updated": len(pr_items) - synced,
        "count": len(list(persisted)),
    }


@router.get("/{owner}/{repo}")
async def list_pull_requests(
    owner: str,
    repo: str,
    state: str = "open",
    page: int = 1,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    user_row = await session.get(User, uuid.UUID(user["id"]))
    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(status_code=401, detail="GitHub OAuth connection required")
    repository = await session.scalar(
        select(Repository).where(
            Repository.owner_id == uuid.UUID(user["id"]),
            Repository.full_name == f"{owner}/{repo}",
        )
    )
    if repository is None:
        raise HTTPException(status_code=404, detail="Personal repository is not synchronized")
    token = decrypt_secret(
        user_row.github_access_token_encrypted,
        get_settings().jwt_secret.get_secret_value(),
    )
    github = GitHubClient(token)
    profile = await github.get_user()
    if owner.lower() != str(profile["login"]).lower():
        raise HTTPException(status_code=403, detail="Organization repositories are not allowed")
    query = select(PullRequest).where(PullRequest.repository_id == repository.id)
    if state != "all":
        query = query.where(PullRequest.state == state)
    persisted = await session.scalars(query.order_by(PullRequest.github_number.desc()))
    return [
        {
            "id": str(item.id),
            "number": item.github_number,
            "title": item.title,
            "state": item.state,
            "head_branch": item.head_ref,
            "base_branch": item.base_ref,
            "repository_name": repository.full_name,
        }
        for item in persisted
    ]


@router.get("/{owner}/{repo}/{number}/files")
async def changed_files(
    owner: str,
    repo: str,
    number: int,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    user_row = await session.get(
        User,
        uuid.UUID(user["id"]),
    )

    if user_row is None or not user_row.github_access_token_encrypted:
        raise HTTPException(
            status_code=401,
            detail="GitHub OAuth connection required",
        )

    repository = await session.scalar(
        select(Repository).where(
            Repository.owner_id == uuid.UUID(user["id"]),
            Repository.full_name == f"{owner}/{repo}",
        )
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Personal repository is not synchronized",
        )

    settings = get_settings()

    token = decrypt_secret(
        user_row.github_access_token_encrypted,
        settings.jwt_secret.get_secret_value(),
    )

    github = GitHubClient(token)
    profile = await github.get_user()

    if owner.lower() != str(profile["login"]).lower():
        raise HTTPException(
            status_code=403,
            detail="Organization repositories are not allowed",
        )

    pull_request = await session.scalar(
        select(PullRequest).where(
            PullRequest.repository_id == repository.id,
            PullRequest.github_number == number,
        )
    )

    if pull_request is None:
        raise HTTPException(
            status_code=404,
            detail="Pull request is not synchronized",
        )

    files = await github.get_changed_files(
        owner,
        repo,
        number,
    )

    try:
        changed = ingest_github_files(
            files,
            max_size_kb=settings.max_review_size_kb,
        )
    except ReviewSizeLimitError as exc:
        raise HTTPException(
            status_code=413,
            detail=str(exc),
        ) from exc

    return [file.__dict__ for file in changed]
