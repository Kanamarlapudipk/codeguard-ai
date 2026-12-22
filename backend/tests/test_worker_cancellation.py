from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select

from app.agents.models import Finding
from app.ai.llm import LLMResponse, LLMUsage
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


async def verify_worker_terminal_state(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    settings = get_settings()

    user_id = uuid.uuid4()
    review_id = uuid.uuid4()

    status_key = f"review:status:{review_id}"
    result_key = f"review:result:{review_id}"
    error_key = f"review:error:{review_id}"

    execution = {
        "security": "completed",
        "bug": "completed",
        "quality": "completed",
        "performance": "completed",
        "test": "completed",
        "documentation": "completed",
    }

    finding = Finding(
        agent_name="bug",
        category="division-by-zero",
        title="Possible division by zero",
        description="The denominator is not validated.",
        file_path="calculator.py",
        line_number=2,
        severity="high",
        confidence=95,
        verified=False,
    )

    provider = AsyncMock()

    provider_name = "ollama" if scenario == "during-generation" else "mock"

    async with open_resources(settings) as resources:
        try:
            async with resources.sessions() as session:
                session.add(
                    User(
                        id=user_id,
                        github_id=(1_000_000_000 + user_id.int % 900_000_000),
                        username=f"worker-cancel-{user_id}",
                    )
                )

                await session.flush()

                session.add(
                    Review(
                        id=review_id,
                        author_id=user_id,
                        status=(
                            ReviewStatus.cancelled
                            if scenario
                            in {
                                "already-cancelled",
                                "stale-cache",
                            }
                            else ReviewStatus.pending
                        ),
                        idempotency_key=(f"worker-cancel-{review_id}"),
                    )
                )

                await session.commit()

            async def cancel_in_database() -> None:
                async with resources.sessions() as session:
                    review = await session.get(
                        Review,
                        review_id,
                        with_for_update=True,
                    )

                    assert review is not None
                    assert review.status == ReviewStatus.running

                    review.status = ReviewStatus.cancelled
                    review.error = None

                    await session.commit()

            async def simulated_agents(
                *args: Any,
                **kwargs: Any,
            ) -> Any:
                if scenario == "during-agents":
                    await cancel_in_database()

                if scenario in {
                    "agent-failure",
                    "failure-cache-error",
                }:
                    failed_execution = dict(execution)
                    failed_execution["security"] = "failed"

                    return [finding], failed_execution

                return [finding], dict(execution)

            run_agents = AsyncMock(side_effect=simulated_agents)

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

            async def simulated_generation(
                *args: Any,
                **kwargs: Any,
            ) -> LLMResponse:
                kwargs["budget"].consume(30)

                await cancel_in_database()

                return LLMResponse(
                    text="Synthetic review summary",
                    usage=LLMUsage(
                        prompt_tokens=20,
                        completion_tokens=10,
                        total_tokens=30,
                    ),
                )

            provider.generate.side_effect = simulated_generation

            if scenario == "already-cancelled":
                await resources.redis.set(
                    status_key,
                    "cancelled",
                    ex=86400,
                )

            elif scenario == "stale-cache":
                await resources.redis.set(
                    status_key,
                    "pending",
                    ex=86400,
                )

            if scenario == "before-persistence":
                original_checkpoint = worker.check_review_cancellation

                checkpoint_count = 0

                async def late_cancellation(
                    *args: Any,
                    **kwargs: Any,
                ) -> None:
                    nonlocal checkpoint_count

                    await original_checkpoint(
                        *args,
                        **kwargs,
                    )

                    checkpoint_count += 1

                    if checkpoint_count == 2:
                        await cancel_in_database()

                monkeypatch.setattr(
                    worker,
                    "check_review_cancellation",
                    late_cancellation,
                )

            redis_client = resources.redis

            if scenario in {
                "failure-cache-error",
                "completion-cache-error",
            }:
                redis_proxy = AsyncMock()

                redis_proxy.get.side_effect = resources.redis.get

                redis_proxy.delete.side_effect = resources.redis.delete

                async def simulated_cache_get(
                    key: str,
                ) -> Any:
                    return await resources.redis.get(key)

                async def simulated_cache_delete(
                    *keys: str,
                ) -> Any:
                    return await resources.redis.delete(*keys)

                redis_proxy.get.side_effect = simulated_cache_get

                redis_proxy.delete.side_effect = simulated_cache_delete

                async def simulated_cache_set(
                    key: str,
                    value: Any,
                    **kwargs: Any,
                ) -> Any:
                    if (
                        scenario == "failure-cache-error"
                        and key == status_key
                        and value == "failed"
                    ):
                        raise ConnectionError("Simulated failure cache error")

                    if scenario == "completion-cache-error" and key == result_key:
                        raise ConnectionError("Simulated completion cache error")

                    return await resources.redis.set(
                        key,
                        value,
                        **kwargs,
                    )

                redis_proxy.set.side_effect = simulated_cache_set

                redis_client = redis_proxy

            result = await worker.process_review_job(
                redis_client,
                {
                    "review_id": str(review_id),
                    "repository_id": "worker-cancellation-test",
                    "pull_request_id": None,
                    "author_id": str(user_id),
                    "input_type": "manual",
                    "code": ("def divide(a, b):\n    return a / b"),
                    "file_path": "calculator.py",
                    "llm_provider": provider_name,
                },
            )

            cancellation_scenarios = {
                "already-cancelled",
                "stale-cache",
                "during-agents",
                "during-generation",
                "before-persistence",
            }

            failure_scenarios = {
                "agent-failure",
                "failure-cache-error",
            }

            if scenario in cancellation_scenarios:
                expected_status = ReviewStatus.cancelled

            elif scenario in failure_scenarios:
                expected_status = ReviewStatus.failed

            else:
                expected_status = ReviewStatus.completed

            assert result["status"] == expected_status.value

            async with resources.sessions() as session:
                stored = await session.get(
                    Review,
                    review_id,
                )

                assert stored is not None
                assert stored.status == expected_status

                stored_findings = list(
                    await session.scalars(
                        select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                    )
                )

                stored_executions = list(
                    await session.scalars(
                        select(AgentExecution).where(AgentExecution.review_id == review_id)
                    )
                )

                if scenario in {
                    "already-cancelled",
                    "stale-cache",
                }:
                    run_agents.assert_not_awaited()
                    provider.generate.assert_not_awaited()

                    assert stored_findings == []
                    assert stored_executions == []

                elif scenario == "during-generation":
                    provider.generate.assert_awaited_once()
                    run_agents.assert_not_awaited()

                    assert stored.token_usage == 30
                    assert stored_findings == []
                    assert stored_executions == []

                else:
                    run_agents.assert_awaited_once()
                    provider.generate.assert_not_awaited()

                if scenario in {
                    "during-agents",
                    "during-generation",
                    "before-persistence",
                }:
                    assert stored.error is None
                    assert stored.quality_score is None
                    assert stored.duration_seconds is not None
                    assert stored.duration_seconds >= 0

                    assert stored.result is not None
                    assert stored.result["findings"] == []
                    assert stored.result["error"] is None

                    assert stored_findings == []

                    assert await resources.redis.get(status_key) == b"cancelled"

                    assert await resources.redis.get(result_key) is None

                    assert await resources.redis.get(error_key) is None

                    if scenario != "during-generation":
                        assert len(stored_executions) == 6

                if scenario in failure_scenarios:
                    assert stored.error == "RuntimeError"
                    assert stored.quality_score is None
                    assert stored.result is not None
                    assert stored.result["findings"] == []
                    assert stored_findings == []

                    assert len(stored_executions) == 6

                    failed_agent = next(
                        item for item in stored_executions if item.agent_name == "security"
                    )

                    assert failed_agent.status == "failed"
                    assert failed_agent.error == "RuntimeError"

                if scenario == "completion-cache-error":
                    assert result["cache_updated"] is False
                    assert stored.error is None
                    assert stored.result is not None
                    assert len(stored_findings) == 1
                    assert len(stored_executions) == 6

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
                status_key,
                result_key,
                error_key,
            )


@pytest.mark.parametrize(
    "scenario",
    [
        "already-cancelled",
        "stale-cache",
        "during-agents",
        "during-generation",
        "before-persistence",
        "agent-failure",
        "failure-cache-error",
        "completion-cache-error",
    ],
)
def test_worker_terminal_state(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_worker_terminal_state(
            monkeypatch,
            scenario,
        )
    )
