import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.limits import (
    ReviewSizeLimitError,
    validate_review_size,
)
from app.ai.review_input import StructuredPRReviewInput
from app.auth import decrypt_secret, get_current_user
from app.core.config import get_settings
from app.db.session import get_session
from app.integrations.github import GitHubClient
from app.models import PullRequest, Repository, Review, ReviewFinding, ReviewStatus, User
from app.services.pr_review import prepare_pr_review
from app.services.queue import enqueue_review
from app.services.review_identity import (
    build_manual_review_key,
    build_pr_review_key,
)

router = APIRouter(prefix="/reviews", tags=["reviews"])


class ReviewRequest(BaseModel):
    repository_id: str
    pull_request_id: str | None = None
    input_type: Literal["manual", "github_pr"] = "manual"
    code: str = Field(default="", max_length=2_000_000)
    file_path: str | None = None
    idempotency_key: str | None = None


class PreparePRReviewRequest(BaseModel):
    repository_id: uuid.UUID
    pull_request_id: uuid.UUID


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
                "error": review.error,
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
    settings = get_settings()

    if body.input_type == "github_pr":
        raise HTTPException(
            status_code=503,
            detail="Structured GitHub PR review is not enabled yet",
        )

    if not body.code.strip():
        raise HTTPException(
            status_code=422,
            detail="Manual review requires non-empty code",
        )

    try:
        validate_review_size(
            body.code,
            settings.max_review_size_kb,
        )
    except ReviewSizeLimitError as exc:
        raise HTTPException(
            status_code=413,
            detail=str(exc),
        ) from exc

    author_id = uuid.UUID(user["id"])

    try:
        repository_uuid = uuid.UUID(body.repository_id)
    except ValueError:
        repository_uuid = None

    repository = (
        await session.get(Repository, repository_uuid)
        if repository_uuid is not None
        else await session.scalar(
            select(Repository).where(
                Repository.owner_id == author_id,
                Repository.full_name == body.repository_id,
            )
        )
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository is not synchronized",
        )

    if repository.owner_id != author_id:
        raise HTTPException(
            status_code=403,
            detail="Forbidden",
        )

    repository_id = repository.id
    pull_request_id: uuid.UUID | None = None

    if body.pull_request_id is not None:
        identifier = body.pull_request_id.strip()

        try:
            pr_uuid = uuid.UUID(identifier)
        except ValueError:
            pr_uuid = None

        query = select(PullRequest).where(
            PullRequest.repository_id == repository_id,
        )

        if pr_uuid is not None:
            query = query.where(
                PullRequest.id == pr_uuid,
            )
        elif identifier.isascii() and identifier.isdigit() and len(identifier) <= 9:
            number = int(identifier)

            if number <= 0:
                raise HTTPException(
                    status_code=422,
                    detail="Invalid pull request identifier",
                )

            query = query.where(
                PullRequest.github_number == number,
            )
        else:
            raise HTTPException(
                status_code=422,
                detail="Invalid pull request identifier",
            )

        pull_request = await session.scalar(query)

        if pull_request is None:
            raise HTTPException(
                status_code=404,
                detail=("Pull request is not synchronized with this repository"),
            )

        pull_request_id = pull_request.id

    key = build_manual_review_key(
        author_id=author_id,
        repository_id=repository_id,
        pull_request_id=pull_request_id,
        code=body.code,
        file_path=body.file_path,
        client_key=body.idempotency_key,
    )

    existing_query = select(Review).where(
        Review.idempotency_key == key,
        Review.author_id == author_id,
        Review.repository_id == repository_id,
    )

    existing_db = await session.scalar(existing_query)

    if existing_db is not None:
        return {
            "review_id": str(existing_db.id),
            "status": existing_db.status.value,
        }

    review_uuid = uuid.uuid4()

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

    try:
        await session.commit()

    except IntegrityError:
        await session.rollback()

        existing_db = await session.scalar(existing_query)

        if existing_db is None:
            raise

        return {
            "review_id": str(existing_db.id),
            "status": existing_db.status.value,
        }

    review_id = str(review_uuid)

    try:
        await redis.set(
            f"review:owner:{review_id}",
            user["id"],
            ex=86400,
        )

        await redis.set(
            f"review:idempotency:{key}",
            review_id,
            ex=86400,
        )

        await redis.set(
            f"review:status:{review_id}",
            "pending",
            ex=86400,
        )

        await enqueue_review(
            redis,
            review_id,
            input_type="manual",
            repository_id=body.repository_id,
            pull_request_id=body.pull_request_id,
            code=body.code,
            file_path=body.file_path,
            idempotency_key=key,
            author_id=user["id"],
        )

    except Exception as exc:
        stored_review = await session.get(
            Review,
            review_uuid,
        )

        if stored_review is not None:
            stored_review.status = ReviewStatus.failed
            stored_review.error = "ReviewQueueError"
            await session.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to queue review",
        ) from exc

    return {
        "review_id": review_id,
        "status": "pending",
    }


@router.post("/prepare-pr")
async def prepare_github_pr_review(
    body: PreparePRReviewRequest,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    settings = get_settings()
    author_id = uuid.UUID(user["id"])

    repository = await session.scalar(
        select(Repository).where(
            Repository.id == body.repository_id,
            Repository.owner_id == author_id,
        )
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository is not synchronized",
        )

    pull_request = await session.scalar(
        select(PullRequest).where(
            PullRequest.id == body.pull_request_id,
            PullRequest.repository_id == repository.id,
        )
    )

    if pull_request is None:
        raise HTTPException(
            status_code=404,
            detail="Pull request is not synchronized with this repository",
        )

    account = await session.get(User, author_id)

    if account is None or not account.github_access_token_encrypted:
        raise HTTPException(
            status_code=401,
            detail="GitHub authentication is required",
        )

    token = decrypt_secret(
        account.github_access_token_encrypted,
        settings.jwt_secret.get_secret_value(),
    )

    github = GitHubClient(token)

    prepared = await prepare_pr_review(
        github=github,
        repository_name=repository.full_name,
        repository_github_id=repository.github_id,
        pull_number=pull_request.github_number,
        max_size_kb=settings.max_review_size_kb,
    )

    try:
        validated = StructuredPRReviewInput.model_validate(prepared.to_payload())

    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="Prepared pull request payload is invalid",
        ) from exc

    key = build_pr_review_key(
        author_id=author_id,
        repository_id=repository.id,
        pull_request_id=pull_request.id,
        head_sha=validated.head_sha,
        base_sha=validated.base_sha,
    )

    existing = await session.scalar(
        select(Review).where(
            Review.idempotency_key == key,
            Review.author_id == author_id,
            Review.repository_id == repository.id,
            Review.pull_request_id == pull_request.id,
        )
    )

    return {
        "input_type": "github_pr",
        "repository_id": str(repository.id),
        "repository_name": validated.repository_name,
        "pull_request_id": str(pull_request.id),
        "pull_number": validated.pull_number,
        "head_sha": validated.head_sha,
        "base_sha": validated.base_sha,
        "idempotency_key": key,
        "ingestion": validated.ingestion.model_dump(mode="json"),
        "existing_review_id": (str(existing.id) if existing is not None else None),
        "existing_review_status": (existing.status.value if existing is not None else None),
        "execution_enabled": False,
    }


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
        "error": review.error,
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
            "evidence": finding.evidence,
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
        raise HTTPException(
            status_code=404,
            detail="Review not found",
        ) from exc

    review = await session.get(
        Review,
        review_uuid,
        with_for_update=True,
    )

    if review is None:
        raise HTTPException(
            status_code=404,
            detail="Review not found",
        )

    if str(review.author_id) != user["id"]:
        raise HTTPException(
            status_code=403,
            detail="Forbidden",
        )

    if review.status == ReviewStatus.cancelled:
        await session.rollback()

        return {
            "review_id": str(review_uuid),
            "status": "cancelled",
        }

    if review.status not in {
        ReviewStatus.pending,
        ReviewStatus.running,
    }:
        raise HTTPException(
            status_code=409,
            detail="Only pending or running reviews can be cancelled",
        )

    review.status = ReviewStatus.cancelled
    review.error = None

    await session.commit()

    redis = request.app.state.resources.redis

    try:
        await redis.set(
            f"review:status:{review_uuid}",
            "cancelled",
            ex=86400,
        )

        await redis.delete(
            f"review:result:{review_uuid}",
            f"review:error:{review_uuid}",
        )

    except Exception:
        logging.getLogger(__name__).warning(
            "Failed to update Redis cancellation state for review %s",
            review_uuid,
        )

    return {
        "review_id": str(review_uuid),
        "status": "cancelled",
    }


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
