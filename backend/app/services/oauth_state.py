from __future__ import annotations

import hmac
import re
from typing import cast

from fastapi import HTTPException, Request, Response
from redis.asyncio import Redis
from redis.exceptions import RedisError

OAUTH_STATE_COOKIE = "codeguard_oauth_state"
OAUTH_STATE_TTL_SECONDS = 600

STATE_PATTERN = re.compile(
    r"[A-Za-z0-9_-]{43}",
    flags=re.ASCII,
)


def valid_oauth_state(value: object) -> bool:
    return isinstance(value, str) and STATE_PATTERN.fullmatch(value) is not None


def get_oauth_redis(request: Request) -> Redis:
    resources = getattr(
        request.app.state,
        "resources",
        None,
    )

    redis = getattr(resources, "redis", None)

    if redis is None:
        raise HTTPException(
            status_code=503,
            detail="OAuth service unavailable",
        )

    return cast(Redis, redis)


async def store_oauth_state(
    request: Request,
    response: Response,
    state: str,
    secure: bool,
) -> None:
    if not valid_oauth_state(state):
        raise HTTPException(
            status_code=503,
            detail="OAuth service unavailable",
        )

    redis = get_oauth_redis(request)

    try:
        stored = await redis.set(
            f"github-oauth:{state}",
            "1",
            ex=OAUTH_STATE_TTL_SECONDS,
            nx=True,
        )

    except (RedisError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="OAuth service unavailable",
        ) from exc

    if not stored:
        raise HTTPException(
            status_code=503,
            detail="OAuth service unavailable",
        )

    response.set_cookie(
        OAUTH_STATE_COOKIE,
        state,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=OAUTH_STATE_TTL_SECONDS,
        path="/",
    )

    response.headers["Cache-Control"] = "no-store"


async def consume_oauth_state(
    request: Request,
    state: str,
) -> None:
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE)

    if (
        not valid_oauth_state(state)
        or not valid_oauth_state(cookie_state)
        or cookie_state is None
        or not hmac.compare_digest(
            state,
            cookie_state,
        )
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired OAuth state",
        )

    redis = get_oauth_redis(request)

    try:
        stored = await redis.getdel(f"github-oauth:{state}")

    except (RedisError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="OAuth service unavailable",
        ) from exc

    if stored not in (b"1", "1"):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired OAuth state",
        )


def clear_oauth_state(
    response: Response,
    secure: bool,
) -> None:
    response.delete_cookie(
        OAUTH_STATE_COOKIE,
        path="/",
        httponly=True,
        secure=secure,
        samesite="lax",
    )

    response.headers["Cache-Control"] = "no-store"
