from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from app.ai.limits import (
    ReviewDeadline,
    ReviewTimeoutError,
    TokenBudget,
)
from app.ai.llm import LLMProvider, LLMResponse

T = TypeVar("T")


@dataclass(frozen=True)
class ExecutionBudgetSnapshot:
    token_limit: int
    tokens_used: int
    tokens_remaining: int
    timeout_seconds: float
    remaining_seconds: float
    generation_attempts: int
    successful_generations: int
    failed_generations: int


class ReviewExecutionBudget:
    """Shared resource controller for a single review."""

    def __init__(
        self,
        max_tokens: int,
        timeout_seconds: float,
    ) -> None:
        self.token_budget = TokenBudget(max_tokens)
        self.deadline = ReviewDeadline(timeout_seconds)

        self._generation_lock = asyncio.Lock()

        self._generation_attempts = 0
        self._successful_generations = 0
        self._failed_generations = 0

    def check(self) -> None:
        self.deadline.check()

        self.token_budget.ensure_available(0)

    async def run(
        self,
        operation: Callable[[], Awaitable[T]],
    ) -> T:
        self.check()

        try:
            result = await asyncio.wait_for(
                operation(),
                timeout=self.deadline.remaining,
            )

        except TimeoutError as exc:
            raise ReviewTimeoutError("Review execution deadline exceeded") from exc

        self.check()

        return result

    async def generate(
        self,
        provider: LLMProvider,
        prompt: str,
        max_tokens: int = 512,
        **kwargs: Any,
    ) -> LLMResponse:
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens <= 0:
            raise ValueError("Generation token limit must be a positive integer")

        if "budget" in kwargs:
            raise ValueError("Generation must use the shared review budget")

        async def generate_locked() -> LLMResponse:
            async with self._generation_lock:
                self.check()

                self.token_budget.ensure_available(1)

                self._generation_attempts += 1

                try:
                    response = await provider.generate(
                        prompt,
                        max_tokens=max_tokens,
                        budget=self.token_budget,
                        **kwargs,
                    )

                    self.check()

                except (Exception, asyncio.CancelledError):
                    self._failed_generations += 1
                    raise

                self._successful_generations += 1

                return response

        return await self.run(generate_locked)

    def snapshot(self) -> ExecutionBudgetSnapshot:
        return ExecutionBudgetSnapshot(
            token_limit=self.token_budget.limit,
            tokens_used=self.token_budget.used,
            tokens_remaining=self.token_budget.remaining,
            timeout_seconds=self.deadline.timeout_seconds,
            remaining_seconds=self.deadline.remaining,
            generation_attempts=self._generation_attempts,
            successful_generations=self._successful_generations,
            failed_generations=self._failed_generations,
        )
