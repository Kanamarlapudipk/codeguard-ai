from __future__ import annotations

from abc import ABC, abstractmethod

from app.agents.models import Finding


class AgentContext:
    def __init__(
        self, code: str, file_path: str | None = None, language: str | None = None
    ) -> None:
        self.code = code
        self.file_path = file_path
        self.language = language


class BaseAgent(ABC):
    name: str

    @abstractmethod
    async def analyze(self, context: AgentContext) -> list[Finding]:
        raise NotImplementedError
