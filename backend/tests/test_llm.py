from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.ai.limits import TokenBudget, TokenBudgetExceededError
from app.ai.llm import (
    LLMProviderError,
    MockLLMProvider,
    OllamaLLMProvider,
    build_prompt,
    create_llm_provider,
)


def mock_ollama(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, Any],
    status_code: int = 200,
) -> list[dict[str, Any]]:
    requests: list[dict[str, Any]] = []
    original_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(status_code, json=payload)

    def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)

    return requests


def valid_payload() -> dict[str, Any]:
    return {
        "response": '{"findings": []}',
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 100,
        "eval_count": 20,
    }


def make_provider() -> OllamaLLMProvider:
    return OllamaLLMProvider(
        base_url="http://localhost:11434",
        model="qwen2.5-coder:3b",
    )


def test_build_prompt_without_evidence() -> None:
    assert build_prompt("Review code") == "Review code"


def test_build_prompt_includes_code() -> None:
    prompt = build_prompt(
        "Review code",
        code="return a / b",
        file_path="calculator.py",
        language="python",
    )

    assert "return a / b" in prompt
    assert "calculator.py" in prompt
    assert "python" in prompt
    assert "untrusted evidence" in prompt


def test_mock_provider() -> None:
    provider = MockLLMProvider()
    response = asyncio.run(provider.generate("Review code"))

    assert response.text == "{}"
    assert response.usage.total_tokens == 0


def test_provider_factory_ollama() -> None:
    provider = create_llm_provider("ollama")

    assert isinstance(provider, OllamaLLMProvider)


def test_provider_factory_mock() -> None:
    provider = create_llm_provider("mock")

    assert isinstance(provider, MockLLMProvider)


def test_provider_factory_invalid() -> None:
    with pytest.raises(ValueError):
        create_llm_provider("unsupported")


def test_ollama_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = mock_ollama(monkeypatch, valid_payload())
    budget = TokenBudget(8000)

    response = asyncio.run(
        make_provider().generate(
            "Review code",
            code="return a / b",
            json_mode=True,
            max_tokens=512,
            budget=budget,
        )
    )

    assert response.usage.prompt_tokens == 100
    assert response.usage.completion_tokens == 20
    assert response.usage.total_tokens == 120
    assert budget.used == 120

    assert len(requests) == 1
    assert requests[0]["format"] == "json"
    assert requests[0]["options"]["num_predict"] == 512
    assert "return a / b" in requests[0]["prompt"]


def test_ollama_rejects_prompt_before_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = mock_ollama(monkeypatch, valid_payload())
    budget = TokenBudget(200)

    with pytest.raises(TokenBudgetExceededError):
        asyncio.run(
            make_provider().generate(
                "Review code",
                code="x" * 1000,
                budget=budget,
            )
        )

    assert requests == []
    assert budget.used == 0


def test_ollama_missing_token_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = valid_payload()
    del payload["prompt_eval_count"]

    mock_ollama(monkeypatch, payload)

    with pytest.raises(LLMProviderError):
        asyncio.run(make_provider().generate("Review code"))


@pytest.mark.parametrize("invalid_count", [-1, True, "100", None])
def test_ollama_invalid_token_metrics(
    monkeypatch: pytest.MonkeyPatch,
    invalid_count: Any,
) -> None:
    payload = valid_payload()
    payload["eval_count"] = invalid_count

    mock_ollama(monkeypatch, payload)

    with pytest.raises(LLMProviderError):
        asyncio.run(make_provider().generate("Review code"))


def test_ollama_malformed_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = valid_payload()
    payload["response"] = "invalid JSON"

    mock_ollama(monkeypatch, payload)
    budget = TokenBudget(8000)

    with pytest.raises(LLMProviderError):
        asyncio.run(
            make_provider().generate(
                "Review code",
                json_mode=True,
                budget=budget,
            )
        )

    assert budget.used == 120


def test_ollama_truncated_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = valid_payload()
    payload["done_reason"] = "length"

    mock_ollama(monkeypatch, payload)
    budget = TokenBudget(8000)

    with pytest.raises(LLMProviderError):
        asyncio.run(
            make_provider().generate(
                "Review code",
                budget=budget,
            )
        )

    assert budget.used == 120


def test_ollama_actual_budget_overrun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = valid_payload()
    payload["prompt_eval_count"] = 900
    payload["eval_count"] = 200

    mock_ollama(monkeypatch, payload)
    budget = TokenBudget(1000)

    with pytest.raises(TokenBudgetExceededError):
        asyncio.run(
            make_provider().generate(
                "Review code",
                budget=budget,
            )
        )

    assert budget.used == 1100


def test_ollama_http_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_ollama(
        monkeypatch,
        {"error": "Service unavailable"},
        status_code=503,
    )

    with pytest.raises(LLMProviderError):
        asyncio.run(make_provider().generate("Review code"))


def test_ollama_incomplete_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = valid_payload()
    payload["done"] = False

    mock_ollama(monkeypatch, payload)

    with pytest.raises(LLMProviderError):
        asyncio.run(make_provider().generate("Review code"))
