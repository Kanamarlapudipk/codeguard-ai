from __future__ import annotations

import math
import time
from dataclasses import dataclass, field


class ReviewLimitError(RuntimeError):
    """Base exception for review resource limits."""


class ReviewSizeLimitError(ReviewLimitError):
    """Raised when review input exceeds the size limit."""


class TokenBudgetExceededError(ReviewLimitError):
    """Raised when the review token budget is exhausted."""


class ReviewTimeoutError(ReviewLimitError):
    """Raised when the review deadline is exceeded."""


def validate_review_bytes(
    size_bytes: int,
    max_size_kb: int,
) -> int:
    if max_size_kb <= 0:
        raise ValueError("max_size_kb must be positive")

    if size_bytes < 0:
        raise ValueError("size_bytes cannot be negative")

    limit_bytes = max_size_kb * 1024

    if size_bytes > limit_bytes:
        raise ReviewSizeLimitError(
            f"Review input is {size_bytes} bytes; maximum allowed is {limit_bytes} bytes"
        )

    return size_bytes


def validate_review_size(
    code: str,
    max_size_kb: int,
) -> int:
    return validate_review_bytes(
        len(code.encode("utf-8")),
        max_size_kb,
    )


@dataclass
class TokenBudget:
    limit: int
    used: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("Token budget must be positive")

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

    def ensure_available(self, tokens: int) -> None:
        if tokens < 0:
            raise ValueError("Token count cannot be negative")

        if self.used > self.limit:
            raise TokenBudgetExceededError(f"Token usage {self.used} exceeded budget {self.limit}")

        if tokens > self.remaining:
            raise TokenBudgetExceededError(
                f"Required {tokens} tokens; remaining budget is {self.remaining}"
            )

    def consume(self, tokens: int) -> None:
        if tokens < 0:
            raise ValueError("Token count cannot be negative")

        self.used += tokens

        if self.used > self.limit:
            raise TokenBudgetExceededError(f"Token usage {self.used} exceeded budget {self.limit}")


@dataclass
class ReviewDeadline:
    timeout_seconds: float
    started_at: float = field(
        default_factory=time.monotonic,
        init=False,
    )

    def __post_init__(self) -> None:
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("Review timeout must be finite and positive")

    @property
    def remaining(self) -> float:
        elapsed = time.monotonic() - self.started_at

        return max(
            0.0,
            self.timeout_seconds - elapsed,
        )

    def check(self) -> None:
        if self.remaining <= 0:
            raise ReviewTimeoutError("Review execution deadline exceeded")


def estimate_prompt_tokens(prompt: str) -> int:
    """Conservative estimate including prompt overhead."""
    return len(prompt.encode("utf-8")) + 128


def plan_generation(
    prompt: str,
    budget: TokenBudget,
    requested_output_tokens: int = 512,
    minimum_output_tokens: int = 128,
) -> int:
    if minimum_output_tokens <= 0:
        raise ValueError("Minimum output tokens must be positive")

    if requested_output_tokens < minimum_output_tokens:
        raise ValueError("Invalid requested output token limit")

    estimated_input = estimate_prompt_tokens(prompt)

    budget.ensure_available(estimated_input + minimum_output_tokens)

    return min(
        requested_output_tokens,
        budget.remaining - estimated_input,
    )
