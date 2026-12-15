import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import decrypt_secret, get_current_user
from app.core.config import get_settings
from app.db.session import get_session
from app.integrations.github import GitHubClient
from app.models import PullRequest, Repository, Review, ReviewFinding, ReviewStatus, User
from app.services.queue import enqueue_review

router = APIRouter(prefix="/reviews", tags=["reviews"])


class ReviewRequest(BaseModel):
    repository_id: str
    pull_request_id: str | None = None
    code: str = Field(max_length=2_000_000)
    file_path: str | None = None
    idempotency_key: str | None = None


class PublishRequest(BaseModel):
    owner: str
    repo: str
    pull_number: int
    summary: str | None = None


@router.get("")
async def list_reviews(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    author_id = uuid.UUID(user["id"])
    stored = await session.scalars(
        select(Review).where(Review.author_id == author_id).order_by(Review.created_at.desc())
    )
    result: list[dict[str, Any]] = []
    for review in stored:
        findings = await session.scalars(
            select(ReviewFinding).where(ReviewFinding.review_id == review.id)
        )
        finding_list = [
            {
                "id": str(finding.id),
                "severity": finding.severity.value,
                "category": finding.category,
                "title": finding.title,
            }
            for finding in findings
        ]
        result.append(
            {
                "id": str(review.id),
                "status": review.status.value,
                "quality_score": review.quality_score,
                "summary": review.summary,
                "result": review.result,
                "findings": finding_list,
                "execution_source": review.execution_source,
                "provider": review.provider,
                "model": review.model,
                "duration_seconds": review.duration_seconds,
                "token_usage": review.token_usage,
                "estimated_cost": review.estimated_cost,
            }
        )
    return result


@router.post("")
async def create_review(
    body: ReviewRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, str]:
    redis = request.app.state.resources.redis
    try:
        repository_uuid = uuid.UUID(body.repository_id)
    except ValueError:
        repository_uuid = None
    repository = (
        await session.get(Repository, repository_uuid)
        if repository_uuid is not None
        else await session.scalar(
            select(Repository).where(
                Repository.owner_id == uuid.UUID(user["id"]),
                Repository.full_name == body.repository_id,
            )
        )
    )
    if repository is None:
        raise HTTPException(status_code=404, detail="Repository is not synchronized")
    if str(repository.owner_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    key = (
        f"{user['id']}:{body.idempotency_key or body.repository_id}:"
        f"{body.pull_request_id or 'playground'}"
    )
    existing = await redis.get(f"review:idempotency:{key}")
    if existing:
        return {"review_id": existing.decode(), "status": "pending"}
    existing_db = await session.scalar(select(Review).where(Review.idempotency_key == key))
    if existing_db:
        return {"review_id": str(existing_db.id), "status": existing_db.status.value}
    review_uuid = uuid.uuid4()
    author_id = uuid.UUID(user["id"])
    repository_id = repository.id
    pull_request_id = None
    if body.pull_request_id:
        try:
            pull_request_id = uuid.UUID(body.pull_request_id)
        except ValueError:
            if body.pull_request_id.isdigit():
                pull_request_id = await session.scalar(
                    select(PullRequest.id).where(
                        PullRequest.repository_id == repository.id,
                        PullRequest.github_number == int(body.pull_request_id),
                    )
                )
    session.add(
        Review(
            id=review_uuid,
            repository_id=repository_id,
            pull_request_id=pull_request_id,
            author_id=author_id,
            status=ReviewStatus.pending,
            idempotency_key=key,
        )
    )
    await session.commit()
    review_id = str(review_uuid)
    await redis.set(f"review:owner:{review_id}", user["id"], ex=86400)
    await redis.set(f"review:idempotency:{key}", review_id, ex=86400)
    await enqueue_review(
        redis,
        review_id,
        repository_id=body.repository_id,
        pull_request_id=body.pull_request_id,
        code=body.code,
        file_path=body.file_path,
        idempotency_key=key,
        author_id=user["id"],
    )
    await redis.set(f"review:status:{review_id}", "pending", ex=86400)
    return {"review_id": review_id, "status": "pending"}


@router.get("/{review_id}")
async def review_status(
    review_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    status = review.status.value
    payload: dict[str, Any] = {
        "review_id": review_id,
        "status": status,
        "quality_score": review.quality_score,
        "summary": review.summary,
        "execution_source": review.execution_source,
        "provider": review.provider,
        "model": review.model,
        "duration_seconds": review.duration_seconds,
        "token_usage": review.token_usage,
        "estimated_cost": review.estimated_cost,
        "result": review.result,
    }
    return payload


@router.get("/{review_id}/findings")
async def review_findings(
    review_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> list[dict[str, Any]]:
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    findings = await session.scalars(
        select(ReviewFinding).where(ReviewFinding.review_id == review_uuid)
    )
    return [
        {
            "id": str(finding.id),
            "agent_name": finding.agent_name,
            "category": finding.category,
            "title": finding.title,
            "description": finding.description,
            "file_path": finding.file_path,
            "line_number": finding.line_number,
            "severity": finding.severity.value,
            "confidence": finding.confidence,
            "remediation": finding.remediation,
            "verified": finding.verified,
        }
        for finding in findings
    ]


@router.post("/{review_id}/cancel")
async def cancel_review(
    review_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, str]:
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    review.status = ReviewStatus.cancelled
    await session.commit()
    redis = request.app.state.resources.redis
    await redis.set(f"review:status:{review_id}", "cancelled", ex=86400)
    return {"review_id": review_id, "status": "cancelled"}


@router.post("/{review_id}/publish")
async def publish_review(
    review_id: str,
    request: Request,
    body: PublishRequest,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    github_token: str | None = Header(default=None, alias="X-GitHub-Token"),
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    user_row = await session.get(User, uuid.UUID(user["id"]))
    if user_row is None or body.owner.lower() != user_row.username.lower():
        raise HTTPException(status_code=403, detail="Organization repositories are not allowed")
    if not github_token:
        user_row = await session.get(User, uuid.UUID(user["id"]))
        if user_row is None or not user_row.github_access_token_encrypted:
            raise HTTPException(status_code=401, detail="GitHub OAuth connection required")
        github_token = decrypt_secret(
            user_row.github_access_token_encrypted,
            get_settings().jwt_secret.get_secret_value(),
        )
    result = review.result or {}
    summary = body.summary or str(result.get("summary", "CodeGuard AI review"))
    findings = cast(list[dict[str, Any]], result.get("findings", []))
    comments = [
        {
            "path": finding["file_path"],
            "line": finding.get("line_number") or 1,
            "body": (
                f"{finding['title']}\n\n{finding['description']}\n\n"
                f"{finding.get('remediation', '')}"
            ),
        }
        for finding in findings
        if finding.get("file_path")
    ]
    return await GitHubClient(github_token).create_review(
        body.owner,
        body.repo,
        body.pull_number,
        summary,
        comments,
    )


@router.get("/{review_id}/export", response_model=None)
async def export_review(
    review_id: str,
    format: str,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any] | StreamingResponse:
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    if review.result is None:
        raise HTTPException(status_code=404, detail="Review result not found")
    result = review.result
    if format.lower() == "json":
        return {"review_id": review_id, **result}
    if format.lower() != "markdown":
        raise HTTPException(status_code=400, detail="format must be json or markdown")

    lines = [
        f"# CodeGuard Review {review_id}",
        "",
        f"**Quality score:** {result.get('quality_score', 'N/A')}",
        "",
        "## Summary",
        str(result.get("summary", "")),
        "",
        "## Findings",
    ]
    findings = cast(list[dict[str, object]], result.get("findings", []))
    for finding in findings:
        lines.extend(
            [
                f"- **[{finding.get('severity', 'info')}] {finding.get('title', '')}**",
                f"  - File: `{finding.get('file_path') or 'N/A'}`",
                f"  - Description: {finding.get('description', '')}",
            ]
        )

    async def content() -> AsyncIterator[str]:
        yield "\n".join(lines)

    return StreamingResponse(
        content(),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="codeguard-{review_id}.md"'},
    )


@router.get("/{review_id}/events")
async def review_events(
    review_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> StreamingResponse:
    redis = request.app.state.resources.redis
    try:
        review_uuid = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    review = await session.get(Review, review_uuid)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")

    async def stream() -> AsyncIterator[str]:
        while True:
            status = await redis.get(f"review:status:{review_id}")
            state = status.decode() if status else review.status.value
            data = json.dumps({"review_id": review_id, "status": state})
            yield f"event: progress\ndata: {data}\n\n"
            if state in {"completed", "failed", "cancelled"}:
                return
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream")
