from __future__ import annotations

import asyncio

from app.agents.base import AgentContext, BaseAgent
from app.agents.models import Finding

SEVERITY_WEIGHT = {"info": 1, "low": 2, "medium": 4, "high": 7, "critical": 10}


def deduplicate(findings: list[Finding]) -> list[Finding]:
    unique: dict[tuple[str, str | None, int | None, str], Finding] = {}
    for finding in findings:
        key = (finding.category, finding.file_path, finding.line_number, finding.title)
        existing = unique.get(key)
        if existing is None or finding.confidence > existing.confidence:
            unique[key] = finding
    return list(unique.values())


def quality_score(findings: list[Finding]) -> int:
    penalty = sum(
        SEVERITY_WEIGHT[finding.severity.value] * finding.confidence // 100 for finding in findings
    )
    return max(0, 100 - penalty)


async def run_agents(
    agents: list[BaseAgent],
    context: AgentContext,
    concurrency: int = 6,
    minimum_confidence: int = 40,
) -> tuple[list[Finding], dict[str, str | None]]:
    semaphore = asyncio.Semaphore(concurrency)

    async def run(agent: BaseAgent) -> tuple[str, list[Finding] | None]:
        async with semaphore:
            try:
                return agent.name, await asyncio.wait_for(agent.analyze(context), timeout=30)
            except Exception:
                return agent.name, None

    outcomes = await asyncio.gather(*(run(agent) for agent in agents))
    findings: list[Finding] = []
    execution: dict[str, str | None] = {}
    for name, result in outcomes:
        if result is None:
            execution[name] = "failed"
        else:
            execution[name] = "completed"
            findings.extend(
                finding for finding in result if finding.confidence >= minimum_confidence
            )
    return deduplicate(findings), execution
