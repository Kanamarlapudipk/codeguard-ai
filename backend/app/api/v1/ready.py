import asyncio
import logging
from collections.abc import Awaitable
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.core.errors import error_response
from app.core.resources import Resources

router = APIRouter(tags=["system"])
logger = logging.getLogger("codeguard")


class Ready(BaseModel):
    status: Literal["ready"] = "ready"


async def check_database(resources: Resources) -> None:
    async with resources.engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def check_redis(resources: Resources) -> None:
    await resources.redis.ping()


async def probe(name: str, check: Awaitable[None], limit: float, request_id: str) -> str | None:
    try:
        await asyncio.wait_for(check, limit)
    except Exception as exc:  # any failure means not ready
        logger.warning(
            f"{name}_unavailable",
            extra={"request_id": request_id, "error_type": type(exc).__name__},
        )
        return name
    return None


@router.get("/ready", response_model=Ready)
async def ready(request: Request) -> Ready | JSONResponse:
    resources: Resources = request.app.state.resources
    limit: float = request.app.state.infra_timeout
    request_id: str = request.state.request_id
    results = await asyncio.gather(
        probe("database", check_database(resources), limit, request_id),
        probe("redis", check_redis(resources), limit, request_id),
    )
    failed = [name for name in results if name]
    if failed:
        message = f"Unavailable: {', '.join(failed)}"
        return error_response(503, "not_ready", message, request_id)
    return Ready()
