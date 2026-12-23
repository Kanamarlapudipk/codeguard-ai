import pytest

from app.ai.limits import (
    ReviewDeadline,
    ReviewSizeLimitError,
    ReviewTimeoutError,
    TokenBudget,
    TokenBudgetExceededError,
    estimate_prompt_tokens,
    plan_generation,
    validate_review_size,
)


def test_review_size_below_limit() -> None:
    assert validate_review_size("hello", 1) == 5


def test_review_size_exact_limit() -> None:
    assert validate_review_size("a" * 1024, 1) == 1024


def test_review_size_above_limit() -> None:
    with pytest.raises(ReviewSizeLimitError):
        validate_review_size("a" * 1025, 1)


def test_review_size_uses_utf8_bytes() -> None:
    code = "\u0c24" * 400

    assert len(code) == 400

    with pytest.raises(ReviewSizeLimitError):
        validate_review_size(code, 1)


def test_invalid_size_limit() -> None:
    with pytest.raises(ValueError):
        validate_review_size("hello", 0)


def test_token_budget_initial_state() -> None:
    budget = TokenBudget(8000)

    assert budget.used == 0
    assert budget.remaining == 8000


def test_token_budget_consumption() -> None:
    budget = TokenBudget(8000)

    budget.consume(165)
    budget.consume(335)

    assert budget.used == 500
    assert budget.remaining == 7500


def test_token_budget_exact_limit() -> None:
    budget = TokenBudget(100)

    budget.consume(100)

    assert budget.remaining == 0


def test_token_budget_preflight_rejection() -> None:
    budget = TokenBudget(100)

    with pytest.raises(TokenBudgetExceededError):
        budget.ensure_available(101)

    assert budget.used == 0


def test_token_budget_actual_overrun() -> None:
    budget = TokenBudget(100)

    with pytest.raises(TokenBudgetExceededError):
        budget.consume(101)

    assert budget.used == 101
    assert budget.remaining == 0


def test_negative_token_consumption() -> None:
    budget = TokenBudget(100)

    with pytest.raises(ValueError):
        budget.consume(-1)


def test_invalid_token_budget() -> None:
    with pytest.raises(ValueError):
        TokenBudget(0)


def test_review_deadline_active() -> None:
    deadline = ReviewDeadline(300)

    deadline.check()

    assert 0 < deadline.remaining <= 300


def test_review_deadline_expired() -> None:
    deadline = ReviewDeadline(1)

    deadline.started_at -= 2

    with pytest.raises(ReviewTimeoutError):
        deadline.check()


@pytest.mark.parametrize(
    "timeout",
    [0.0, -1.0, float("inf"), float("nan")],
)
def test_invalid_review_timeout(timeout: float) -> None:
    with pytest.raises(ValueError):
        ReviewDeadline(timeout)


def test_prompt_estimate_includes_overhead() -> None:
    assert estimate_prompt_tokens("hello") == 133


def test_prompt_estimate_uses_utf8() -> None:
    assert estimate_prompt_tokens("\u0c24") == 131


def test_generation_plan_with_available_budget() -> None:
    budget = TokenBudget(8000)

    assert plan_generation("hello", budget) == 512


def test_generation_plan_reduces_output_limit() -> None:
    budget = TokenBudget(400)

    assert plan_generation("hello", budget) == 267


def test_generation_plan_rejects_oversized_prompt() -> None:
    budget = TokenBudget(200)

    with pytest.raises(TokenBudgetExceededError):
        plan_generation("hello", budget)


def test_generation_plan_respects_previous_usage() -> None:
    budget = TokenBudget(1000)
    budget.consume(700)

    assert plan_generation("hello", budget) == 167


def test_generation_plan_does_not_consume_tokens() -> None:
    budget = TokenBudget(8000)

    plan_generation("hello", budget)

    assert budget.used == 0


def test_generation_plan_invalid_output_limit() -> None:
    budget = TokenBudget(8000)

    with pytest.raises(ValueError):
        plan_generation(
            "hello",
            budget,
            requested_output_tokens=64,
        )


def test_token_budget_detects_existing_overrun() -> None:
    budget = TokenBudget(100)

    with pytest.raises(TokenBudgetExceededError):
        budget.consume(101)

    assert budget.used == 101
    assert budget.remaining == 0

    with pytest.raises(TokenBudgetExceededError):
        budget.ensure_available(0)


def test_token_budget_allows_exact_limit() -> None:
    budget = TokenBudget(100)

    budget.consume(100)

    assert budget.used == 100
    assert budget.remaining == 0

    budget.ensure_available(0)

    with pytest.raises(TokenBudgetExceededError):
        budget.ensure_available(1)


def test_token_budget_overrun_cannot_be_reused() -> None:
    budget = TokenBudget(100)

    with pytest.raises(TokenBudgetExceededError):
        budget.consume(150)

    with pytest.raises(TokenBudgetExceededError):
        budget.ensure_available(1)

    assert budget.used == 150
    assert budget.remaining == 0
