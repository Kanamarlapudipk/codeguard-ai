from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class LLMResponse:
    text: str
    usage: LLMUsage


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        raise NotImplementedError


class MockLLMProvider(LLMProvider):
    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        return LLMResponse(text="{}", usage=LLMUsage())


class OllamaLLMProvider(LLMProvider):
    def __init__(self, base_url: str, model: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "prompt": prompt, "stream": False},
            )
            response.raise_for_status()
            payload = response.json()
        text = str(payload.get("response", ""))
        usage = LLMUsage(
            prompt_tokens=int(payload.get("prompt_eval_count", 0)),
            completion_tokens=int(payload.get("eval_count", 0)),
            total_tokens=int(payload.get("prompt_eval_count", 0))
            + int(payload.get("eval_count", 0)),
        )
        return LLMResponse(text=text, usage=usage)


def create_llm_provider(
    provider: str, model: str = "mock", base_url: str = "http://localhost:11434"
) -> LLMProvider:
    if provider.lower() in {"ollama", "local"}:
        return OllamaLLMProvider(base_url, model)
    return MockLLMProvider()
