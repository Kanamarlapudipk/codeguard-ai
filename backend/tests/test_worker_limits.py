from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select

from app.ai.limits import TokenBudgetExceededError
from app.ai.llm import LLMProviderError
from app.core.config import get_settings
from app.core.resources import open_resources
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


async def verify_failed_review(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    expected_error: str,
) -> None:
    settings = get_settings()

    code = "def divide(a, b):\n    return a / b"
    provider_name = "mock"

    provider = AsyncMock()

    if scenario == "oversized":
        code = "x" * (settings.max_review_size_kb * 1024 + 1)

    elif scenario == "provider-failure":
        provider_name = "ollama"

        provider.generate.side_effect = LLMProviderError("Simulated provider failure")

    elif scenario == "budget-exceeded":
        provider_name = "ollama"

        provider.generate.side_effect = TokenBudgetExceededError(
            "Simulated token budget exhaustion"
        )

    elif scenario == "timeout":
        provider_name = "ollama"

        monkeypatch.setattr(
            settings,
            "review_timeout_seconds",
            0.05,
        )

        async def slow_generate(
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            await asyncio.sleep(1)

        provider.generate.side_effect = slow_generate

    elif scenario == "agent-failure":
        monkeypatch.setattr(
            worker,
            "run_agents",
            AsyncMock(
                return_value=(
                    [],
                    {"security": "failed"},
                )
            ),
        )

    else:
        raise ValueError("Unknown test scenario")

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    async with open_resources(settings) as resources:
        async with resources.sessions() as session:
            user = User(
                github_id=(1_000_000_000 + uuid.uuid4().int % 900_000_000),
                username=f"worker-limit-{uuid.uuid4()}",
            )

            session.add(user)
            await session.flush()

            review = Review(
                author_id=user.id,
                status=ReviewStatus.pending,
                idempotency_key=f"limit-{uuid.uuid4()}",
            )

            session.add(review)
            await session.flush()

            review_id = review.id
            user_id = user.id

            await session.commit()

        try:
            result = await worker.process_review_job(
                resources.redis,
                {
                    "review_id": str(review_id),
                    "repository_id": "worker-test",
                    "pull_request_id": "worker-test",
                    "code": code,
                    "file_path": "calculator.py",
                    "author_id": str(user_id),
                    "llm_provider": provider_name,
                },
            )

            assert result["status"] == "failed"

            status = await resources.redis.get(f"review:status:{review_id}")

            assert status == b"failed"

            error = await resources.redis.get(f"review:error:{review_id}")

            assert error == expected_error.encode()

            stored_result = await resources.redis.get(f"review:result:{review_id}")

            assert stored_result is None

            async with resources.sessions() as session:
                persisted = await session.get(
                    Review,
                    review_id,
                )

                assert persisted is not None
                assert persisted.status == ReviewStatus.failed
                assert persisted.error == expected_error

                findings = list(
                    await session.scalars(
                        select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                    )
                )

                assert findings == []

            if scenario == "oversized":
                provider.generate.assert_not_awaited()

            elif scenario in {
                "provider-failure",
                "budget-exceeded",
                "timeout",
            }:
                provider.generate.assert_awaited_once()

        finally:
            async with resources.sessions() as session:
                await session.execute(
                    delete(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )

                await session.execute(
                    delete(AgentExecution).where(AgentExecution.review_id == review_id)
                )

                await session.execute(delete(Review).where(Review.id == review_id))

                await session.execute(delete(User).where(User.id == user_id))

                await session.commit()

            await resources.redis.delete(
                f"review:status:{review_id}",
                f"review:error:{review_id}",
                f"review:result:{review_id}",
            )


def test_worker_rejects_oversized_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(
        verify_failed_review(
            monkeypatch,
            "oversized",
            "ReviewSizeLimitError",
        )
    )


def test_worker_handles_provider_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(
        verify_failed_review(
            monkeypatch,
            "provider-failure",
            "LLMProviderError",
        )
    )


def test_worker_handles_token_budget_exhaustion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(
        verify_failed_review(
            monkeypatch,
            "budget-exceeded",
            "TokenBudgetExceededError",
        )
    )


def test_worker_handles_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(
        verify_failed_review(
            monkeypatch,
            "timeout",
            "TimeoutError",
        )
    )


def test_worker_rejects_failed_agent_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(
        verify_failed_review(
            monkeypatch,
            "agent-failure",
            "RuntimeError",
        )
    )
