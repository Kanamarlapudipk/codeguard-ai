from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, cast

from redis.asyncio import Redis

QUEUE_KEY = "codeguard:reviews"


async def enqueue_review(redis: Redis, review_id: str, **payload: Any) -> str:
    job_id = str(uuid.uuid4())
    message = json.dumps({"job_id": job_id, "review_id": review_id, **payload})
    await redis.rpush(QUEUE_KEY, message)
    return job_id


async def dequeue_review(redis: Redis, timeout: int = 5) -> dict[str, Any] | None:
    result = await redis.blpop(QUEUE_KEY, timeout=timeout)
    if not result:
        return None
    return cast(dict[str, Any], json.loads(result[1]))


async def process_one(
    redis: Redis,
    handler: Callable[[dict[str, Any]], Awaitable[Any]],
    timeout: int = 5,
) -> Any | None:
    job = await dequeue_review(redis, timeout)
    if job is None:
        return None
    try:
        return await handler(job)
    except Exception:
        await redis.rpush(f"{QUEUE_KEY}:retry", json.dumps(job))
        raise
