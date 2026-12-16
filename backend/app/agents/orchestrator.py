from __future__ import annotations

from app.agents.base import AgentContext
from app.agents.specialized import (
    BugAgent,
    DocumentationAgent,
    PerformanceAgent,
    QualityAgent,
    SecurityAgent,
    TestAgent,
)
from app.agents.supervisor import quality_score, run_agents


async def orchestrate_review(code: str, file_path: str | None = None) -> dict[str, object]:
    context = AgentContext(code=code, file_path=file_path)
    findings, execution = await run_agents(
        [
            SecurityAgent(),
            BugAgent(),
            QualityAgent(),
            PerformanceAgent(),
            TestAgent(),
            DocumentationAgent(),
        ],
        context,
    )
    severity_rank = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1}
    findings.sort(
        key=lambda item: (severity_rank[item.severity.value], item.confidence), reverse=True
    )
    return {
        "findings": [finding.model_dump() for finding in findings],
        "quality_score": quality_score(findings),
        "agent_executions": execution,
        "summary": f"{len(findings)} findings identified; human review is required.",
    }
