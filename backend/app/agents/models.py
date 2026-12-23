from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Severity(StrEnum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Finding(BaseModel):
    agent_name: str
    category: str
    title: str
    description: str
    file_path: str | None = None
    line_number: int | None = None
    severity: Severity
    confidence: int = Field(ge=0, le=100)
    remediation: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    verified: bool = False
