from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.ai.execution_budget import ReviewExecutionBudget
from app.ai.limits import (
    ReviewTimeoutError,
    TokenBudgetExceededError,
)
from app.ai.llm import LLMProviderError, LLMResponse, LLMUsage


def make_response(tokens: int = 100) -> LLMResponse:
    return LLMResponse(
        text="Review response",
        usage=LLMUsage(
            prompt_tokens=tokens // 2,
            completion_tokens=tokens - tokens // 2,
            total_tokens=tokens,
        ),
    )


def make_provider(tokens: int = 100) -> AsyncMock:
    provider = AsyncMock()

    async def generate(
        prompt: str,
        **kwargs: Any,
    ) -> LLMResponse:
        budget = kwargs["budget"]
        budget.ensure_available(tokens)
        budget.consume(tokens)

        return make_response(tokens)

    provider.generate.side_effect = generate

    return provider


def test_initial_budget_snapshot() -> None:
    controller = ReviewExecutionBudget(
        max_tokens=8000,
        timeout_seconds=300,
    )

    snapshot = controller.snapshot()

    assert snapshot.token_limit == 8000
    assert snapshot.tokens_used == 0
    assert snapshot.tokens_remaining == 8000
    assert snapshot.timeout_seconds == 300
    assert 0 < snapshot.remaining_seconds <= 300
    assert snapshot.generation_attempts == 0
    assert snapshot.successful_generations == 0
    assert snapshot.failed_generations == 0


@pytest.mark.parametrize("max_tokens", [0, -1])
def test_rejects_invalid_token_budget(
    max_tokens: int,
) -> None:
    with pytest.raises(ValueError):
        ReviewExecutionBudget(
            max_tokens=max_tokens,
            timeout_seconds=300,
        )


@pytest.mark.parametrize(
    "timeout",
    [0, -1, float("inf"), float("nan")],
)
def test_rejects_invalid_deadline(
    timeout: float,
) -> None:
    with pytest.raises(ValueError):
        ReviewExecutionBudget(
            max_tokens=8000,
            timeout_seconds=timeout,
        )


def test_runs_async_operation() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        async def operation() -> str:
            return "completed"

        result = await controller.run(operation)

        assert result == "completed"

    asyncio.run(scenario())


def test_propagates_operation_failure() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        async def operation() -> None:
            raise RuntimeError("Operation failed")

        with pytest.raises(
            RuntimeError,
            match="Operation failed",
        ):
            await controller.run(operation)

    asyncio.run(scenario())


def test_enforces_operation_timeout() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 0.05)

        async def operation() -> None:
            await asyncio.sleep(1)

        with pytest.raises(ReviewTimeoutError):
            await controller.run(operation)

    asyncio.run(scenario())


def test_rejects_expired_deadline_before_operation() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        controller.deadline.started_at -= 301

        operation = AsyncMock()

        with pytest.raises(ReviewTimeoutError):
            await controller.run(operation)

        operation.assert_not_called()

    asyncio.run(scenario())


def test_successful_generation() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = make_provider(100)

        response = await controller.generate(
            provider,
            "Review this code",
        )

        assert response.text == "Review response"
        assert response.usage.total_tokens == 100

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 100
        assert snapshot.tokens_remaining == 7900
        assert snapshot.generation_attempts == 1
        assert snapshot.successful_generations == 1
        assert snapshot.failed_generations == 0

    asyncio.run(scenario())


def test_shares_tokens_across_generations() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(1000, 300)
        provider = make_provider(200)

        for index in range(3):
            await controller.generate(
                provider,
                f"Review chunk {index}",
            )

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 600
        assert snapshot.tokens_remaining == 400
        assert snapshot.generation_attempts == 3
        assert snapshot.successful_generations == 3
        assert snapshot.failed_generations == 0

    asyncio.run(scenario())


def test_passes_shared_budget_to_provider() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = make_provider()

        await controller.generate(
            provider,
            "Review code",
            max_tokens=256,
            code="return True",
            file_path="main.py",
            json_mode=True,
        )

        provider.generate.assert_awaited_once_with(
            "Review code",
            max_tokens=256,
            budget=controller.token_budget,
            code="return True",
            file_path="main.py",
            json_mode=True,
        )

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "max_tokens",
    [0, -1, True, False, 1.5, "512", None],
)
def test_rejects_invalid_generation_limit(
    max_tokens: Any,
) -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = make_provider()

        with pytest.raises(ValueError):
            await controller.generate(
                provider,
                "Review code",
                max_tokens=max_tokens,
            )

        provider.generate.assert_not_awaited()

    asyncio.run(scenario())


def test_rejects_external_budget_override() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = make_provider()

        with pytest.raises(
            ValueError,
            match="shared review budget",
        ):
            await controller.generate(
                provider,
                "Review code",
                budget=object(),
            )

        provider.generate.assert_not_awaited()

    asyncio.run(scenario())


def test_rejects_generation_after_token_exhaustion() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(100, 300)
        provider = make_provider(100)

        await controller.generate(
            provider,
            "First chunk",
        )

        with pytest.raises(TokenBudgetExceededError):
            await controller.generate(
                provider,
                "Second chunk",
            )

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 100
        assert snapshot.tokens_remaining == 0
        assert snapshot.generation_attempts == 1
        assert snapshot.successful_generations == 1

        provider.generate.assert_awaited_once()

    asyncio.run(scenario())


def test_tracks_provider_budget_failure() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(150, 300)
        provider = make_provider(100)

        await controller.generate(
            provider,
            "First chunk",
        )

        with pytest.raises(TokenBudgetExceededError):
            await controller.generate(
                provider,
                "Second chunk",
            )

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 100
        assert snapshot.tokens_remaining == 50
        assert snapshot.generation_attempts == 2
        assert snapshot.successful_generations == 1
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_tracks_provider_failure() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = AsyncMock()

        provider.generate.side_effect = LLMProviderError("Simulated provider failure")

        with pytest.raises(LLMProviderError):
            await controller.generate(
                provider,
                "Review code",
            )

        snapshot = controller.snapshot()

        assert snapshot.generation_attempts == 1
        assert snapshot.successful_generations == 0
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_preserves_reported_usage_after_failure() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(1000, 300)
        provider = AsyncMock()

        async def generate(
            prompt: str,
            **kwargs: Any,
        ) -> LLMResponse:
            kwargs["budget"].consume(150)

            raise LLMProviderError("Invalid generated response")

        provider.generate.side_effect = generate

        with pytest.raises(LLMProviderError):
            await controller.generate(
                provider,
                "Review code",
            )

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 150
        assert snapshot.tokens_remaining == 850
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_enforces_generation_timeout() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 0.05)
        provider = AsyncMock()

        async def slow_generate(
            *args: Any,
            **kwargs: Any,
        ) -> LLMResponse:
            await asyncio.sleep(1)

            return make_response()

        provider.generate.side_effect = slow_generate

        with pytest.raises(ReviewTimeoutError):
            await controller.generate(
                provider,
                "Review code",
            )

        snapshot = controller.snapshot()

        assert snapshot.generation_attempts == 1
        assert snapshot.successful_generations == 0
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_serializes_concurrent_generations() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(1000, 300)
        provider = AsyncMock()

        active = 0
        peak_active = 0

        async def generate(
            prompt: str,
            **kwargs: Any,
        ) -> LLMResponse:
            nonlocal active, peak_active

            active += 1
            peak_active = max(peak_active, active)

            try:
                await asyncio.sleep(0.01)

                kwargs["budget"].consume(100)

                return make_response(100)

            finally:
                active -= 1

        provider.generate.side_effect = generate

        responses = await asyncio.gather(
            *(
                controller.generate(
                    provider,
                    f"Chunk {index}",
                )
                for index in range(5)
            )
        )

        assert len(responses) == 5
        assert peak_active == 1

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 500
        assert snapshot.tokens_remaining == 500
        assert snapshot.successful_generations == 5

    asyncio.run(scenario())


def test_concurrent_requests_share_token_limit() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(250, 300)
        provider = make_provider(100)

        results = await asyncio.gather(
            *(
                controller.generate(
                    provider,
                    f"Chunk {index}",
                )
                for index in range(3)
            ),
            return_exceptions=True,
        )

        successes = [result for result in results if isinstance(result, LLMResponse)]

        failures = [
            result
            for result in results
            if isinstance(
                result,
                TokenBudgetExceededError,
            )
        ]

        assert len(successes) == 2
        assert len(failures) == 1

        snapshot = controller.snapshot()

        assert snapshot.tokens_used == 200
        assert snapshot.tokens_remaining == 50
        assert snapshot.successful_generations == 2
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_tracks_cancelled_generation() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)
        provider = AsyncMock()

        started = asyncio.Event()

        async def generate(
            *args: Any,
            **kwargs: Any,
        ) -> LLMResponse:
            started.set()

            await asyncio.sleep(10)

            return make_response()

        provider.generate.side_effect = generate

        task = asyncio.create_task(
            controller.generate(
                provider,
                "Review code",
            )
        )

        await asyncio.wait_for(
            started.wait(),
            timeout=1,
        )

        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

        snapshot = controller.snapshot()

        assert snapshot.generation_attempts == 1
        assert snapshot.successful_generations == 0
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_releases_generation_lock_after_failure() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        failing_provider = AsyncMock()

        failing_provider.generate.side_effect = LLMProviderError("Provider failed")

        with pytest.raises(LLMProviderError):
            await controller.generate(
                failing_provider,
                "First chunk",
            )

        response = await controller.generate(
            make_provider(100),
            "Second chunk",
        )

        assert response.usage.total_tokens == 100

        snapshot = controller.snapshot()

        assert snapshot.generation_attempts == 2
        assert snapshot.successful_generations == 1
        assert snapshot.failed_generations == 1

    asyncio.run(scenario())


def test_deadline_is_not_reset_between_operations() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        initial_start = controller.deadline.started_at

        await controller.generate(
            make_provider(),
            "First chunk",
        )

        await controller.generate(
            make_provider(),
            "Second chunk",
        )

        assert controller.deadline.started_at == initial_start

    asyncio.run(scenario())


def test_remaining_time_decreases() -> None:
    async def scenario() -> None:
        controller = ReviewExecutionBudget(8000, 300)

        before = controller.snapshot().remaining_seconds

        await asyncio.sleep(0.01)

        after = controller.snapshot().remaining_seconds

        assert after < before

    asyncio.run(scenario())
