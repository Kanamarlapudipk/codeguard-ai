"""Needs running PostgreSQL and Redis, and `alembic upgrade head`."""

import asyncio
import os
import uuid

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.resources import open_resources
from app.db.session import get_session
from app.main import create_app

pytestmark = pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1")


def test_ready_with_real_services() -> None:
    with TestClient(create_app(get_settings())) as client:
        assert client.get("/api/v1/ready").status_code == 200


def test_session_pgvector_and_redis() -> None:
    async def run() -> None:
        async with open_resources(get_settings()) as resources:
            async with resources.sessions() as session:
                distance = await session.scalar(text("SELECT '[1,2]'::vector <-> '[1,2]'::vector"))
            assert distance == 0
            key = f"test:{uuid.uuid4()}"
            await resources.redis.set(key, "1", ex=10)
            assert await resources.redis.get(key) == b"1"
            await resources.redis.delete(key)

    asyncio.run(run())


def test_session_dependency() -> None:
    app = create_app(get_settings())

    @app.get("/one")
    async def one(session: AsyncSession = Depends(get_session)) -> int | None:  # noqa: B008
        value: int | None = await session.scalar(text("SELECT 1"))
        return value

    with TestClient(app) as client:
        assert client.get("/one").json() == 1
