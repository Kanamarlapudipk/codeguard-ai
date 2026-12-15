import json
import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models import PullRequest, Repository, Review, ReviewStatus
from app.services.queue import enqueue_review
from app.services.webhooks import require_verified_webhook

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/github")
async def github_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> dict[str, str]:
    payload = await require_verified_webhook(request)
    event = request.headers.get("X-GitHub-Event", "")
    delivery = request.headers.get("X-Github-Delivery", "")
    redis = request.app.state.resources.redis
    if delivery:
        replay_key = f"github:webhook:{delivery}"
        if await redis.get(replay_key):
            return {"status": "duplicate"}
        await redis.set(replay_key, "1", ex=86400)
    data = json.loads(payload)
    if event == "pull_request" and data.get("action") in {"opened", "synchronize", "reopened"}:
        pr = data["pull_request"]
        repo = data["repository"]
        repository = await session.scalar(
            select(Repository).where(Repository.github_id == int(repo["id"]))
        )
        if repository is None:
            return {"status": "ignored", "reason": "repository-not-connected"}
        pull_request = await session.scalar(
            select(PullRequest).where(
                PullRequest.repository_id == repository.id,
                PullRequest.github_number == int(pr["number"]),
            )
        )
        if pull_request is None:
            pull_request = PullRequest(
                repository_id=repository.id,
                github_number=int(pr["number"]),
                title=str(pr["title"]),
                head_sha=str(pr["head"]["sha"]),
                base_sha=str(pr["base"]["sha"]),
                head_ref=str(pr["head"]["ref"]),
                base_ref=str(pr["base"]["ref"]),
                state=str(pr["state"]),
            )
            session.add(pull_request)
            await session.flush()
        review_uuid = uuid.uuid4()
        review_id = str(review_uuid)
        session.add(
            Review(
                id=review_uuid,
                repository_id=repository.id,
                pull_request_id=pull_request.id,
                author_id=repository.owner_id,
                status=ReviewStatus.pending,
            )
        )
        await session.commit()
        await redis.set(f"review:status:{review_id}", "pending", ex=86400)
        await redis.set(f"review:owner:{review_id}", str(repository.owner_id), ex=86400)
        await enqueue_review(
            redis,
            review_id,
            repository_id=str(repo["id"]),
            pull_request_id=str(pr["id"]),
            event="pull_request",
            author_id=str(repository.owner_id),
        )
        return {"status": "scheduled", "review_id": review_id}
    return {"status": "ignored"}
