from __future__ import annotations

import asyncio
import json
import os
import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.agents.models import Finding
from app.auth import get_current_user
from app.core.config import get_settings
from app.core.resources import open_resources
from app.main import create_app
from app.models import (
    AgentExecution,
    Review,
    ReviewFinding,
    ReviewStatus,
    User,
)
from app.services import worker

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1",
)


async def verify_finding_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()

    user_id = uuid.uuid4()
    other_user_id = uuid.uuid4()
    review_id = uuid.uuid4()

    evidence = {
        "source": "github_pr_chunk",
        "chunk_index": 0,
        "local_line": 2,
        "original_line": 42,
        "line_mapping_verified": True,
        "is_added_line": True,
        "details": {
            "reason": "Possible division by zero",
            "conditions": ["b == 0"],
        },
    }

    finding = Finding(
        agent_name="bug",
        category="division-by-zero",
        title="Possible division by zero",
        description=("The denominator is not validated before division."),
        file_path="src/calculator.py",
        line_number=42,
        severity="high",
        confidence=95,
        remediation="Validate the denominator before division.",
        evidence=evidence,
        verified=False,
    )

    execution = {
        "security": "completed",
        "bug": "completed",
        "quality": "completed",
        "performance": "completed",
        "test": "completed",
        "documentation": "completed",
    }

    run_agents = AsyncMock(
        return_value=(
            [finding],
            execution,
        )
    )

    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "run_agents",
        run_agents,
    )

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    async with open_resources(settings) as resources:
        try:
            # Create isolated test records.

            async with resources.sessions() as session:
                session.add_all(
                    [
                        User(
                            id=user_id,
                            github_id=(1_000_000_000 + user_id.int % 400_000_000),
                            username=f"persistence-{user_id}",
                        ),
                        User(
                            id=other_user_id,
                            github_id=(1_400_000_000 + other_user_id.int % 400_000_000),
                            username=f"persistence-{other_user_id}",
                        ),
                    ]
                )

                await session.flush()

                session.add(
                    Review(
                        id=review_id,
                        author_id=user_id,
                        status=ReviewStatus.pending,
                        idempotency_key=(f"persistence-{review_id}"),
                    )
                )

                await session.commit()

            # Execute the actual worker with synthetic findings.

            result = await worker.process_review_job(
                resources.redis,
                {
                    "review_id": str(review_id),
                    "repository_id": "worker-persistence-test",
                    "pull_request_id": None,
                    "input_type": "manual",
                    "code": ("def divide(a, b):\n    return a / b"),
                    "file_path": "src/calculator.py",
                    "author_id": str(user_id),
                    "llm_provider": "mock",
                },
            )

            assert result["status"] == "completed"

            run_agents.assert_awaited_once()
            provider.generate.assert_not_awaited()

            # Verify PostgreSQL persistence using a new session.

            async with resources.sessions() as session:
                stored_review = await session.get(
                    Review,
                    review_id,
                )

                assert stored_review is not None
                assert stored_review.status == ReviewStatus.completed
                assert stored_review.error is None
                assert stored_review.execution_source == "mock"
                assert stored_review.result is not None

                stored_findings = list(
                    await session.scalars(
                        select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                    )
                )

                assert len(stored_findings) == 1

                stored = stored_findings[0]

                assert stored.agent_name == finding.agent_name
                assert stored.category == finding.category
                assert stored.title == finding.title
                assert stored.description == finding.description
                assert stored.file_path == "src/calculator.py"
                assert stored.line_number == 42
                assert stored.severity.value == "high"
                assert stored.confidence == 95
                assert stored.remediation == finding.remediation
                assert stored.evidence == evidence
                assert stored.verified is False

                database_result = stored_review.result

                assert len(database_result["findings"]) == 1

                database_finding = database_result["findings"][0]

                assert database_finding["evidence"] == evidence
                assert database_finding["line_number"] == 42
                assert database_finding["verified"] is False

                stored_executions = list(
                    await session.scalars(
                        select(AgentExecution).where(AgentExecution.review_id == review_id)
                    )
                )

                assert len(stored_executions) == len(execution)

                assert {item.agent_name for item in stored_executions} == set(execution)

            # Verify the Redis result.

            redis_status = await resources.redis.get(f"review:status:{review_id}")

            assert redis_status == b"completed"

            redis_result = await resources.redis.get(f"review:result:{review_id}")

            assert redis_result is not None

            cached_result = json.loads(redis_result)

            assert cached_result == database_result

            cached_finding = cached_result["findings"][0]

            assert cached_finding["evidence"] == evidence
            assert cached_finding["line_number"] == 42
            assert cached_finding["verified"] is False

            # Verify the authenticated findings API.

            app = create_app(settings)

            async def current_user() -> dict[str, str]:
                return {"id": str(user_id)}

            async def other_user() -> dict[str, str]:
                return {"id": str(other_user_id)}

            app.dependency_overrides[get_current_user] = current_user

            with TestClient(app) as client:
                response = client.get(f"/api/v1/reviews/{review_id}/findings")

                assert response.status_code == 200, response.text

                findings = response.json()

                assert isinstance(findings, list)
                assert len(findings) == 1

                api_finding = findings[0]

                assert api_finding["evidence"] == evidence
                assert api_finding["file_path"] == "src/calculator.py"
                assert api_finding["line_number"] == 42
                assert api_finding["verified"] is False
                assert api_finding["severity"] == "high"
                assert api_finding["confidence"] == 95

                # Verify that another user cannot read the finding.

                app.dependency_overrides[get_current_user] = other_user

                forbidden = client.get(f"/api/v1/reviews/{review_id}/findings")

                assert forbidden.status_code in {403, 404}

                assert "Possible division by zero" not in forbidden.text

        finally:
            # Delete only records created by this test.

            async with resources.sessions() as session:
                await session.execute(
                    delete(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )

                await session.execute(
                    delete(AgentExecution).where(AgentExecution.review_id == review_id)
                )

                await session.execute(delete(Review).where(Review.id == review_id))

                await session.execute(delete(User).where(User.id.in_([user_id, other_user_id])))

                await session.commit()

            await resources.redis.delete(
                f"review:status:{review_id}",
                f"review:error:{review_id}",
                f"review:result:{review_id}",
                f"review:owner:{review_id}",
            )


def test_worker_persists_finding_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(verify_finding_persistence(monkeypatch))
