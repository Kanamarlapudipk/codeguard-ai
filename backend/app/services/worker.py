from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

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
from app.ai.llm import create_llm_provider
from app.core.config import get_settings
from app.db.session import create_engine
from app.models import AgentExecution, Review, ReviewFinding, ReviewStatus, Severity
from app.services.queue import process_one


async def run_worker(
    redis: Redis,
    handler: Callable[[dict[str, Any]], Awaitable[Any]],
    max_iterations: int | None = None,
) -> None:
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        await process_one(redis, handler, timeout=1)
        iterations += 1


async def process_review_job(redis: Redis, job: dict[str, Any]) -> dict[str, Any]:
    review_id = str(job["review_id"])
    if await redis.get(f"review:status:{review_id}") == b"cancelled":
        return {"review_id": review_id, "status": "cancelled"}
    await redis.set(f"review:status:{review_id}", "running", ex=86400)
    started = datetime.now(UTC)
    settings = get_settings()
    engine = create_engine(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        review = await session.get(Review, uuid.UUID(review_id))
        if review is not None:
            review.status = ReviewStatus.running
            await session.commit()
    await engine.dispose()
    try:
        code = str(job.get("code", ""))
        file_path = job.get("file_path")
        provider_name = str(job.get("llm_provider") or settings.llm_provider).lower()
        execution_source = "mock" if provider_name == "mock" else "real"
        provider = create_llm_provider(
            provider_name,
            settings.default_model,
            settings.llm_base_url,
        )
        llm_usage_tokens: int | None = None
        llm_model: str | None = None
        llm_response_text: str | None = None
        if provider_name != "mock":
            llm_model = settings.default_model
            llm_response = await provider.generate(
                "Summarize this pull request review request. Do not publish changes.",
                code=code,
                file_path=file_path,
            )
            llm_usage_tokens = (
                llm_response.usage.total_tokens if llm_response.usage.total_tokens > 0 else None
            )
            llm_response_text = llm_response.text
        context = AgentContext(
            file_path=str(file_path) if file_path else None,
            code=code,
            language="python" if str(file_path or "").endswith(".py") else None,
        )
        agents = [
            SecurityAgent(),
            BugAgent(),
            QualityAgent(),
            PerformanceAgent(),
            TestAgent(),
            DocumentationAgent(),
        ]
        findings, execution = await run_agents(agents, context)
        serialized = [
            {
                "agent_name": finding.agent_name,
                "category": finding.category,
                "title": finding.title,
                "description": finding.description,
                "file_path": finding.file_path or file_path,
                "line_number": finding.line_number,
                "severity": finding.severity.value,
                "confidence": finding.confidence,
                "remediation": finding.remediation,
                "verified": finding.verified,
            }
            for finding in findings
        ]
        duration = round((datetime.now(UTC) - started).total_seconds(), 6)
        settings = get_settings()
        engine = create_engine(settings)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions() as session:
                review = await session.get(Review, uuid.UUID(review_id))
                if review is not None:
                    review.status = ReviewStatus.completed
                    review.quality_score = quality_score(findings)
                    review.summary = (
                        f"CodeGuard analyzed the submitted code and found "
                        f"{len(findings)} finding(s)."
                    )
                    review.execution_source = execution_source
                    review.provider = provider_name
                    review.model = llm_model if execution_source == "real" else None
                    review.duration_seconds = duration
                    review.token_usage = llm_usage_tokens
                    review.estimated_cost = None
                    review.result = {
                        "summary": review.summary,
                        "quality_score": review.quality_score,
                        "findings": serialized,
                        "agent_execution": execution,
                        "duration_seconds": duration,
                        "execution_source": execution_source,
                        "provider": provider_name,
                        "model": llm_model,
                        "token_usage": llm_usage_tokens,
                        "estimated_cost": None,
                        "llm_summary": llm_response_text,
                    }
                    for finding in findings:
                        session.add(
                            ReviewFinding(
                                review=review,
                                agent_name=finding.agent_name,
                                category=finding.category,
                                title=finding.title,
                                description=finding.description,
                                file_path=finding.file_path
                                or (str(file_path) if file_path else None),
                                line_number=finding.line_number,
                                severity=Severity(finding.severity.value),
                                confidence=finding.confidence,
                                remediation=finding.remediation,
                                verified=finding.verified,
                            )
                        )
                    for agent_name, status in execution.items():
                        session.add(
                            AgentExecution(
                                review=review,
                                agent_name=agent_name,
                                status=status or "failed",
                                started_at=started,
                                completed_at=datetime.now(UTC),
                            )
                        )
                    await session.commit()
        finally:
            await engine.dispose()
        result = {
            "summary": (
                f"CodeGuard analyzed the submitted code and found {len(findings)} finding(s)."
            ),
            "quality_score": quality_score(findings),
            "findings": serialized,
            "agent_execution": execution,
            "duration_seconds": duration,
            "execution_source": execution_source,
            "provider": provider_name,
            "model": llm_model,
            "token_usage": llm_usage_tokens,
            "estimated_cost": None,
            "llm_summary": llm_response_text,
        }
        await redis.set(f"review:result:{review_id}", json.dumps(result), ex=86400)
        await redis.set(f"review:status:{review_id}", "completed", ex=86400)
        return {"review_id": review_id, "status": "completed", "result": result}
    except Exception as exc:
        await redis.set(f"review:status:{review_id}", "failed", ex=86400)
        await redis.set(
            f"review:error:{review_id}",
            type(exc).__name__,
            ex=86400,
        )
        settings = get_settings()
        engine = create_engine(settings)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions() as session:
                review = await session.get(Review, uuid.UUID(review_id))
                if review is not None:
                    review.status = ReviewStatus.failed
                    review.error = type(exc).__name__
                    await session.commit()
        finally:
            await engine.dispose()
        return {"review_id": review_id, "status": "failed"}
