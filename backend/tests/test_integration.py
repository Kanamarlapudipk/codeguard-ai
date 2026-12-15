"""Needs running PostgreSQL and Redis, and `alembic upgrade head`."""

import asyncio
import os
import uuid

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.core.config import get_settings
from app.core.resources import open_resources
from app.db.session import get_session
from app.main import create_app
from app.models import (
    AgentExecution,
    Repository,
    Review,
    ReviewFinding,
    ReviewStatus,
    User,
)

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1",
)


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
    async def one(
        session: AsyncSession = Depends(get_session),  # noqa: B008
    ) -> int | None:
        value: int | None = await session.scalar(text("SELECT 1"))
        return value

    with TestClient(app) as client:
        assert client.get("/one").json() == 1


def test_review_worker_persists_status_findings_and_agent_execution() -> None:
    async def run() -> None:
        from app.services.worker import process_review_job

        async with open_resources(get_settings()) as resources:
            async with resources.sessions() as session:
                user = User(
                    github_id=1_000_000_000 + uuid.uuid4().int % 900_000_000,
                    username=f"worker-{uuid.uuid4()}",
                )
                session.add(user)
                await session.flush()
                review = Review(
                    author_id=user.id,
                    status=ReviewStatus.pending,
                    idempotency_key=f"worker-{uuid.uuid4()}",
                )
                session.add(review)
                await session.commit()
                review_id = str(review.id)
                user_id = str(user.id)

            result = await process_review_job(
                resources.redis,
                {
                    "review_id": review_id,
                    "repository_id": "worker",
                    "pull_request_id": "worker",
                    "code": 'api_key = "secret-value"',
                    "file_path": "config.py",
                    "author_id": user_id,
                    "llm_provider": "mock",
                },
            )
            assert result["status"] == "completed"

            async with resources.sessions() as session:
                persisted = await session.get(Review, uuid.UUID(review_id))
                assert persisted is not None
                assert persisted.status.value == "completed"
                finding_rows = list(
                    await session.scalars(
                        select(ReviewFinding).where(ReviewFinding.review_id == persisted.id)
                    )
                )
                assert any(item.category == "hardcoded-secret" for item in finding_rows)
                execution_rows = list(
                    await session.scalars(
                        select(AgentExecution).where(AgentExecution.review_id == persisted.id)
                    )
                )
                assert len(execution_rows) == 6
                for finding in finding_rows:
                    await session.delete(finding)
                for execution in execution_rows:
                    await session.delete(execution)
                await session.flush()
                await session.delete(persisted)
                persisted_user = await session.get(User, uuid.UUID(user_id))
                if persisted_user is not None:
                    await session.delete(persisted_user)
                await session.commit()

    asyncio.run(run())


def test_review_api_lifecycle_with_database_and_redis() -> None:
    async def setup_user() -> tuple[User, Repository]:
        async with open_resources(get_settings()) as resources:
            async with resources.sessions() as session:
                user = User(
                    github_id=2_000_000_000 + uuid.uuid4().int % 100_000_000,
                    username=f"api-{uuid.uuid4()}",
                )
                session.add(user)
                await session.commit()
                await session.refresh(user)
                repository = Repository(
                    owner_id=user.id,
                    github_id=8_000_000,
                    full_name=f"{user.username}/demo",
                    default_branch="main",
                )
                session.add(repository)
                await session.commit()
                await session.refresh(repository)
                return user, repository

    user, repository = asyncio.run(setup_user())
    app = create_app(get_settings())

    async def current_user() -> dict[str, str]:
        return {"id": str(user.id)}

    app.dependency_overrides[get_current_user] = current_user
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/reviews",
            json={
                "repository_id": str(repository.id),
                "pull_request_id": None,
                "code": 'api_key = "test"',
                "file_path": "config.py",
                "idempotency_key": f"lifecycle-{uuid.uuid4()}",
            },
        )
        assert created.status_code == 200
        review_id = created.json()["review_id"]

        listed = client.get("/api/v1/reviews")
        assert listed.status_code == 200
        assert any(item["id"] == review_id for item in listed.json())

        status = client.get(f"/api/v1/reviews/{review_id}")
        assert status.status_code == 200
        assert status.json()["review_id"] == review_id

        findings = client.get(f"/api/v1/reviews/{review_id}/findings")
        assert findings.status_code == 200
        assert isinstance(findings.json(), list)

        cancelled = client.post(f"/api/v1/reviews/{review_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

    async def cleanup() -> None:
        async with open_resources(get_settings()) as resources:
            async with resources.sessions() as session:
                persisted = await session.scalar(select(Review).where(Review.author_id == user.id))
                if persisted is not None:
                    await session.delete(persisted)
                persisted_repository = await session.get(Repository, repository.id)
                if persisted_repository is not None:
                    await session.delete(persisted_repository)
                persisted_user = await session.get(User, user.id)
                if persisted_user is not None:
                    await session.delete(persisted_user)
                await session.commit()

    asyncio.run(cleanup())
