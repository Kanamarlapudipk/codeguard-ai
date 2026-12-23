from __future__ import annotations

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select

from app.agents.models import Finding
from app.ai.llm import (
    LLMProviderError,
    LLMResponse,
    LLMUsage,
)
from app.core.config import get_settings
from app.core.resources import open_resources
from app.models import (
    AgentExecution,
    PullRequest,
    Repository,
    Review,
    ReviewFinding,
    ReviewStatus,
    User,
)
from app.services import worker

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1",
)

AGENT_EXECUTION = {
    "security": "completed",
    "bug": "completed",
    "quality": "completed",
    "performance": "completed",
    "test": "completed",
    "documentation": "completed",
}

FILE_PATH = "src/calculator.py"
HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40


def make_chunk(
    chunk_index: int,
    original_line: int,
) -> dict[str, Any]:
    return {
        "file_path": FILE_PATH,
        "language": "python",
        "chunk_index": chunk_index,
        "lines": [
            {
                "kind": "context",
                "old_line": original_line - 1,
                "new_line": original_line - 1,
                "content": "def divide(a, b):",
            },
            {
                "kind": "removed",
                "old_line": original_line,
                "new_line": None,
                "content": "    return 0",
            },
            {
                "kind": "added",
                "old_line": None,
                "new_line": original_line,
                "content": "    return a / b",
            },
        ],
    }


def make_finding(
    local_line: int | None = 2,
    confidence: int = 95,
) -> Finding:
    return Finding(
        agent_name="bug",
        category="division-by-zero",
        title="Possible division by zero",
        description=("The denominator is not validated before division."),
        file_path=FILE_PATH,
        line_number=local_line,
        severity="high",
        confidence=confidence,
        remediation="Validate the denominator.",
        evidence={
            "reason": "Denominator may be zero",
        },
        verified=False,
    )


@asynccontextmanager
async def structured_review_fixture(
    chunk_count: int = 1,
):
    settings = get_settings()

    user_id = uuid.uuid4()
    repository_id = uuid.uuid4()
    pull_request_id = uuid.uuid4()
    review_id = uuid.uuid4()

    username = f"structured-{user_id.hex}"
    repository_name = f"{username}/calculator"

    chunks = [
        make_chunk(
            chunk_index=index,
            original_line=42 + index * 20,
        )
        for index in range(chunk_count)
    ]

    job: dict[str, Any] = {
        "job_id": str(uuid.uuid4()),
        "review_id": str(review_id),
        "repository_id": str(repository_id),
        "pull_request_id": str(pull_request_id),
        "author_id": str(user_id),
        "input_type": "github_pr",
        "llm_provider": "mock",
        "structured_input": {
            "input_type": "github_pr",
            "repository_name": repository_name,
            "pull_number": 2,
            "head_sha": HEAD_SHA,
            "base_sha": BASE_SHA,
            "chunks": chunks,
            "ingestion": {
                "total_files": 1,
                "accepted_files": 1,
                "truncated_files": 0,
                "total_patch_bytes": 256 * chunk_count,
                "complete": True,
                "skipped_files": [],
                "chunk_count": chunk_count,
            },
        },
    }

    async with open_resources(settings) as resources:
        try:
            async with resources.sessions() as session:
                session.add(
                    User(
                        id=user_id,
                        github_id=(1_000_000_000 + user_id.int % 900_000_000),
                        username=username,
                    )
                )

                await session.flush()

                session.add(
                    Repository(
                        id=repository_id,
                        owner_id=user_id,
                        github_id=(1_000_000_000 + repository_id.int % 900_000_000),
                        full_name=repository_name,
                        default_branch="main",
                        private=False,
                    )
                )

                await session.flush()

                session.add(
                    PullRequest(
                        id=pull_request_id,
                        repository_id=repository_id,
                        github_number=2,
                        title="Synthetic calculator changes",
                        head_sha=HEAD_SHA,
                        base_sha=BASE_SHA,
                        head_ref="feature/calculator",
                        base_ref="main",
                        state="open",
                    )
                )

                await session.flush()

                session.add(
                    Review(
                        id=review_id,
                        author_id=user_id,
                        repository_id=repository_id,
                        pull_request_id=pull_request_id,
                        status=ReviewStatus.pending,
                        idempotency_key=(f"structured-test-{review_id}"),
                    )
                )

                await session.commit()

            yield resources, job

        finally:
            async with resources.sessions() as session:
                await session.execute(
                    delete(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )

                await session.execute(
                    delete(AgentExecution).where(AgentExecution.review_id == review_id)
                )

                await session.execute(delete(Review).where(Review.id == review_id))

                await session.execute(delete(PullRequest).where(PullRequest.id == pull_request_id))

                await session.execute(delete(Repository).where(Repository.id == repository_id))

                await session.execute(delete(User).where(User.id == user_id))

                await session.commit()

            await resources.redis.delete(
                f"review:status:{review_id}",
                f"review:error:{review_id}",
                f"review:result:{review_id}",
                f"review:owner:{review_id}",
            )


async def verify_successful_structured_review(
    monkeypatch: pytest.MonkeyPatch,
    chunk_count: int,
) -> None:
    provider = AsyncMock()

    run_agents = AsyncMock(
        return_value=(
            [make_finding()],
            AGENT_EXECUTION.copy(),
        )
    )

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    monkeypatch.setattr(
        worker,
        "run_agents",
        run_agents,
    )

    async with structured_review_fixture(
        chunk_count=chunk_count,
    ) as (resources, job):
        review_id = uuid.UUID(job["review_id"])

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        assert result["status"] == "completed", result

        assert run_agents.await_count == chunk_count

        provider.generate.assert_not_awaited()

        expected_lines = [42 + index * 20 for index in range(chunk_count)]

        # Verify the code passed to the agents.

        for call in run_agents.await_args_list:
            context = call.args[1]

            assert context.file_path == FILE_PATH
            assert context.language == "python"

            assert context.code == ("def divide(a, b):\n    return a / b")

            assert "return 0" not in context.code

        # Verify the worker result.

        review_result = result["result"]
        metadata = review_result["metadata"]
        execution = metadata["execution"]

        assert review_result["execution_source"] == "mock"
        assert review_result["provider"] == "mock"
        assert review_result["analysis_mode"] == "rule_based"

        assert review_result["token_usage"] is None

        assert metadata["schema_version"] == 1
        assert metadata["input_type"] == "github_pr"

        assert metadata["repository_name"] == (job["structured_input"]["repository_name"])

        assert metadata["pull_number"] == 2
        assert metadata["head_sha"] == HEAD_SHA
        assert metadata["base_sha"] == BASE_SHA

        assert metadata["complete"] is True
        assert metadata["incomplete_reasons"] == []

        assert metadata["ingestion"] == (job["structured_input"]["ingestion"])

        assert execution["status"] == "completed"

        assert execution["chunks"] == {
            "total_chunks": chunk_count,
            "processed_chunks": chunk_count,
            "skipped_chunks": 0,
            "failed_chunks": 0,
            "pending_chunks": 0,
            "complete": True,
        }

        assert execution["findings"] == {
            "total_findings": chunk_count,
            "accepted_findings": chunk_count,
            "rejected_findings": 0,
            "duplicate_findings": 0,
        }

        assert execution["budget"]["tokens_used"] == 0

        assert execution["budget"]["generation_attempts"] == 0

        assert len(review_result["findings"]) == chunk_count

        assert (
            sorted(finding["line_number"] for finding in review_result["findings"])
            == expected_lines
        )

        # Verify PostgreSQL persistence.

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.completed

            assert stored_review.error is None

            assert stored_review.author_id == uuid.UUID(job["author_id"])

            assert stored_review.repository_id == uuid.UUID(job["repository_id"])

            assert stored_review.pull_request_id == uuid.UUID(job["pull_request_id"])

            assert stored_review.execution_source == "mock"
            assert stored_review.provider == "mock"
            assert stored_review.token_usage is None

            assert stored_review.duration_seconds is not None
            assert stored_review.duration_seconds >= 0

            assert stored_review.result == review_result

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding)
                    .where(ReviewFinding.review_id == review_id)
                    .order_by(ReviewFinding.line_number)
                )
            )

            assert len(stored_findings) == chunk_count

            for index, finding in enumerate(stored_findings):
                assert finding.file_path == FILE_PATH

                assert finding.line_number == expected_lines[index]

                assert finding.agent_name == "bug"
                assert finding.severity.value == "high"
                assert finding.confidence == 95
                assert finding.verified is False

                evidence = finding.evidence

                assert evidence is not None

                assert evidence["source"] == "github_pr_chunk"
                assert evidence["chunk_index"] == index
                assert evidence["local_line"] == 2

                assert evidence["original_line"] == expected_lines[index]

                assert evidence["line_mapping_verified"] is True
                assert evidence["is_added_line"] is True

                assert evidence["reason"] == ("Denominator may be zero")

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert len(stored_executions) == 6

            assert {item.agent_name for item in stored_executions} == set(AGENT_EXECUTION)

            assert all(item.status == "completed" for item in stored_executions)

        # Verify Redis and PostgreSQL consistency.

        redis_status = await resources.redis.get(f"review:status:{review_id}")

        assert redis_status == b"completed"

        redis_result = await resources.redis.get(f"review:result:{review_id}")

        assert redis_result is not None

        assert json.loads(redis_result) == review_result

        redis_error = await resources.redis.get(f"review:error:{review_id}")

        assert redis_error is None


@pytest.mark.parametrize(
    "chunk_count",
    [1, 2, 3],
)
def test_successful_structured_review(
    monkeypatch: pytest.MonkeyPatch,
    chunk_count: int,
) -> None:
    asyncio.run(
        verify_successful_structured_review(
            monkeypatch,
            chunk_count,
        )
    )


async def verify_structured_review_coverage(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    chunk_count = 2 if scenario == "deletion-only" else 1

    async with structured_review_fixture(
        chunk_count=chunk_count,
    ) as (resources, job):
        review_id = uuid.UUID(job["review_id"])

        payload = job["structured_input"]
        ingestion = payload["ingestion"]

        expected_reasons: set[str] = set()

        expected_rejected = 0
        expected_duplicates = 0
        expected_skipped = 0

        agent_findings = [make_finding()]

        if scenario == "partial-ingestion":
            ingestion.update(
                {
                    "total_files": 2,
                    "complete": False,
                    "skipped_files": [
                        {
                            "path": "package-lock.json",
                            "reason": "excluded_file",
                        }
                    ],
                }
            )

            expected_reasons.add("partial_ingestion")

        elif scenario == "truncated-patch":
            ingestion.update(
                {
                    "truncated_files": 1,
                    "complete": False,
                }
            )

            expected_reasons.add("partial_ingestion")

        elif scenario == "unchanged-line":
            agent_findings.append(make_finding(local_line=1))

            expected_rejected = 1

            expected_reasons.add("rejected_findings")

        elif scenario == "invalid-line":
            agent_findings.append(make_finding(local_line=999))

            expected_rejected = 1

            expected_reasons.add("rejected_findings")

        elif scenario == "wrong-file":
            invalid_finding = make_finding()

            invalid_finding.file_path = "src/unrelated.py"

            agent_findings.append(invalid_finding)

            expected_rejected = 1

            expected_reasons.add("rejected_findings")

        elif scenario == "duplicate-findings":
            agent_findings = [
                make_finding(confidence=70),
                make_finding(confidence=95),
            ]

            expected_duplicates = 1

        elif scenario == "deletion-only":
            payload["chunks"][1]["lines"] = [
                {
                    "kind": "removed",
                    "old_line": 62,
                    "new_line": None,
                    "content": "obsolete_function()",
                }
            ]

            expected_skipped = 1

            expected_reasons.add("skipped_chunks")

        elif scenario == "zero-findings":
            agent_findings = []

        else:
            raise ValueError("Unknown coverage scenario")

        run_agents = AsyncMock(
            return_value=(
                agent_findings,
                AGENT_EXECUTION.copy(),
            )
        )

        monkeypatch.setattr(
            worker,
            "run_agents",
            run_agents,
        )

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        assert result["status"] == "completed", result

        provider.generate.assert_not_awaited()

        expected_processed = chunk_count - expected_skipped

        assert run_agents.await_count == expected_processed

        expected_accepted = 0 if scenario == "zero-findings" else 1

        review_result = result["result"]
        metadata = review_result["metadata"]
        execution = metadata["execution"]

        # Verify coverage and completeness.

        assert metadata["complete"] is (not expected_reasons)

        assert set(metadata["incomplete_reasons"]) == expected_reasons

        assert metadata["ingestion"] == ingestion

        assert execution["status"] == "completed"

        assert execution["chunks"] == {
            "total_chunks": chunk_count,
            "processed_chunks": expected_processed,
            "skipped_chunks": expected_skipped,
            "failed_chunks": 0,
            "pending_chunks": 0,
            "complete": expected_skipped == 0,
        }

        # Verify finding accounting.

        assert execution["findings"] == {
            "total_findings": (expected_accepted + expected_rejected + expected_duplicates),
            "accepted_findings": expected_accepted,
            "rejected_findings": expected_rejected,
            "duplicate_findings": expected_duplicates,
        }

        assert len(review_result["findings"]) == expected_accepted

        if expected_reasons:
            assert "Review coverage is incomplete." in review_result["summary"]
        else:
            assert "Review coverage is incomplete." not in review_result["summary"]

        if expected_accepted:
            accepted = review_result["findings"][0]

            assert accepted["file_path"] == FILE_PATH
            assert accepted["line_number"] == 42
            assert accepted["confidence"] == 95
            assert accepted["verified"] is False

            assert accepted["evidence"]["is_added_line"] is True

        # Verify PostgreSQL persistence.

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.completed

            assert stored_review.error is None

            assert stored_review.result == review_result

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            assert len(stored_findings) == expected_accepted

            for finding in stored_findings:
                assert finding.file_path == FILE_PATH
                assert finding.line_number == 42
                assert finding.confidence == 95
                assert finding.verified is False

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert len(stored_executions) == 6

        # Verify Redis consistency.

        assert await resources.redis.get(f"review:status:{review_id}") == b"completed"

        cached_result = await resources.redis.get(f"review:result:{review_id}")

        assert cached_result is not None

        assert json.loads(cached_result) == review_result

        assert await resources.redis.get(f"review:error:{review_id}") is None


@pytest.mark.parametrize(
    "scenario",
    [
        "partial-ingestion",
        "truncated-patch",
        "unchanged-line",
        "invalid-line",
        "wrong-file",
        "duplicate-findings",
        "deletion-only",
        "zero-findings",
    ],
)
def test_structured_review_coverage(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_structured_review_coverage(
            monkeypatch,
            scenario,
        )
    )


async def verify_structured_identity_rejection(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    provider = AsyncMock()
    run_agents = AsyncMock()
    provider_factory = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        provider_factory,
    )

    monkeypatch.setattr(
        worker,
        "run_agents",
        run_agents,
    )

    async with structured_review_fixture() as (
        resources,
        job,
    ):
        review_id = uuid.UUID(job["review_id"])
        repository_id = uuid.UUID(job["repository_id"])
        pull_request_id = uuid.UUID(job["pull_request_id"])

        payload = job["structured_input"]

        if scenario == "author-mismatch":
            job["author_id"] = str(uuid.uuid4())

        elif scenario == "repository-id-mismatch":
            job["repository_id"] = str(uuid.uuid4())

        elif scenario == "pull-request-id-mismatch":
            job["pull_request_id"] = str(uuid.uuid4())

        elif scenario == "repository-name-mismatch":
            payload["repository_name"] = "unrelated-owner/unrelated-repository"

        elif scenario == "pull-number-mismatch":
            payload["pull_number"] = 999

        elif scenario == "head-sha-mismatch":
            payload["head_sha"] = "c" * 40

        elif scenario == "base-sha-mismatch":
            payload["base_sha"] = "d" * 40

        elif scenario == "closed-pull-request":
            async with resources.sessions() as session:
                pull_request = await session.get(
                    PullRequest,
                    pull_request_id,
                )

                assert pull_request is not None

                pull_request.state = "closed"

                await session.commit()

        elif scenario == "persisted-head-changed":
            async with resources.sessions() as session:
                pull_request = await session.get(
                    PullRequest,
                    pull_request_id,
                )

                assert pull_request is not None

                pull_request.head_sha = "e" * 40

                await session.commit()

        elif scenario == "persisted-base-changed":
            async with resources.sessions() as session:
                pull_request = await session.get(
                    PullRequest,
                    pull_request_id,
                )

                assert pull_request is not None

                pull_request.base_sha = "f" * 40

                await session.commit()

        elif scenario == "persisted-name-changed":
            async with resources.sessions() as session:
                repository = await session.get(
                    Repository,
                    repository_id,
                )

                assert repository is not None

                repository.full_name += "-renamed"

                await session.commit()

        else:
            raise ValueError("Unknown identity scenario")

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        assert result["status"] == "failed", result

        assert result["error"] == ("ReviewIdentityError")

        # Reject the job before creating a provider
        # or executing any agent.

        provider_factory.assert_not_called()
        provider.generate.assert_not_awaited()
        run_agents.assert_not_awaited()

        # An invalid job must not modify the
        # legitimate review record.

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.pending

            assert stored_review.error is None
            assert stored_review.result is None
            assert stored_review.quality_score is None
            assert stored_review.duration_seconds is None
            assert stored_review.token_usage is None

            assert stored_review.repository_id == repository_id

            assert stored_review.pull_request_id == pull_request_id

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            assert stored_findings == []

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert stored_executions == []

        # Rejecting an invalid job must not
        # overwrite the legitimate Redis state.

        assert await resources.redis.get(f"review:status:{review_id}") is None

        assert await resources.redis.get(f"review:result:{review_id}") is None

        assert await resources.redis.get(f"review:error:{review_id}") is None


@pytest.mark.parametrize(
    "scenario",
    [
        "author-mismatch",
        "repository-id-mismatch",
        "pull-request-id-mismatch",
        "repository-name-mismatch",
        "pull-number-mismatch",
        "head-sha-mismatch",
        "base-sha-mismatch",
        "closed-pull-request",
        "persisted-head-changed",
        "persisted-base-changed",
        "persisted-name-changed",
    ],
)
def test_structured_identity_rejection(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_structured_identity_rejection(
            monkeypatch,
            scenario,
        )
    )


async def verify_revision_change_during_execution(
    monkeypatch: pytest.MonkeyPatch,
    revision: str,
) -> None:
    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    async with structured_review_fixture() as (
        resources,
        job,
    ):
        review_id = uuid.UUID(job["review_id"])

        pull_request_id = uuid.UUID(job["pull_request_id"])

        async def simulated_agents(
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            # Simulate a PR revision update while
            # the worker is analyzing its chunks.

            async with resources.sessions() as session:
                pull_request = await session.get(
                    PullRequest,
                    pull_request_id,
                )

                assert pull_request is not None

                if revision == "head":
                    pull_request.head_sha = "c" * 40

                elif revision == "base":
                    pull_request.base_sha = "d" * 40

                elif revision == "state":
                    pull_request.state = "closed"

                else:
                    raise ValueError("Unknown revision scenario")

                await session.commit()

            return (
                [make_finding()],
                AGENT_EXECUTION.copy(),
            )

        run_agents = AsyncMock(side_effect=simulated_agents)

        monkeypatch.setattr(
            worker,
            "run_agents",
            run_agents,
        )

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        assert result["status"] == "failed", result

        run_agents.assert_awaited_once()
        provider.generate.assert_not_awaited()

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.failed

            assert stored_review.error == ("ReviewIdentityError")

            assert stored_review.quality_score is None
            assert stored_review.result is not None

            assert stored_review.result["findings"] == []

            metadata = stored_review.result["metadata"]

            assert metadata["complete"] is False

            assert metadata["execution"]["status"] == "failed"

            assert "execution_not_completed" in metadata["incomplete_reasons"]

            assert metadata["head_sha"] == HEAD_SHA
            assert metadata["base_sha"] == BASE_SHA

            assert metadata["execution"]["chunks"]["processed_chunks"] == 1

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            assert stored_findings == []

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert len(stored_executions) == 6

        assert await resources.redis.get(f"review:status:{review_id}") == b"failed"

        assert await resources.redis.get(f"review:error:{review_id}") == b"ReviewIdentityError"

        assert await resources.redis.get(f"review:result:{review_id}") is None


@pytest.mark.parametrize(
    "revision",
    ["head", "base", "state"],
)
def test_revision_change_during_execution(
    monkeypatch: pytest.MonkeyPatch,
    revision: str,
) -> None:
    asyncio.run(
        verify_revision_change_during_execution(
            monkeypatch,
            revision,
        )
    )


async def verify_structured_execution_limits(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    settings = get_settings()

    test_settings = settings.model_copy(
        update={
            "max_token_budget": 1000,
            "review_timeout_seconds": (1.0 if scenario == "timeout" else 30.0),
        }
    )

    monkeypatch.setattr(
        worker,
        "get_settings",
        lambda: test_settings,
    )

    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    generation_count = 0
    observed_budgets: list[Any] = []

    async def simulated_generation(
        *args: Any,
        **kwargs: Any,
    ) -> LLMResponse:
        nonlocal generation_count

        generation_count += 1

        budget = kwargs["budget"]

        observed_budgets.append(budget)

        if scenario == "provider-failure" and generation_count == 2:
            raise LLMProviderError("Synthetic provider failure")

        if scenario == "timeout" and generation_count == 2:
            await asyncio.sleep(3)

        usage = 300

        if scenario == "token-overrun" and generation_count == 2:
            usage = 800

        elif scenario == "exact-budget":
            usage = 500

        budget.consume(usage)

        return LLMResponse(
            text=(f"Synthetic summary {generation_count}"),
            usage=LLMUsage(
                prompt_tokens=usage - 50,
                completion_tokens=50,
                total_tokens=usage,
            ),
        )

    provider.generate.side_effect = simulated_generation

    agent_count = 0

    async def simulated_agents(
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        nonlocal agent_count

        agent_count += 1

        execution = AGENT_EXECUTION.copy()

        if scenario == "agent-failure" and agent_count == 2:
            execution["security"] = "failed"

        return [make_finding()], execution

    run_agents = AsyncMock(side_effect=simulated_agents)

    monkeypatch.setattr(
        worker,
        "run_agents",
        run_agents,
    )

    chunk_count = 2 if scenario == "exact-budget" else 3

    async with structured_review_fixture(
        chunk_count=chunk_count,
    ) as (resources, job):
        review_id = uuid.UUID(job["review_id"])

        job["llm_provider"] = "ollama"

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        successful = scenario in {
            "shared-budget",
            "exact-budget",
        }

        expected_status = ReviewStatus.completed if successful else ReviewStatus.failed

        assert result["status"] == expected_status.value, result

        # Every generation must share the same
        # token budget object.

        assert observed_budgets

        assert all(budget is observed_budgets[0] for budget in observed_budgets)

        expected_tokens = {
            "shared-budget": 900,
            "exact-budget": 1000,
            "token-overrun": 1100,
            "provider-failure": 300,
            "timeout": 300,
            "agent-failure": 600,
        }[scenario]

        expected_error = {
            "shared-budget": None,
            "exact-budget": None,
            "token-overrun": ("TokenBudgetExceededError"),
            "provider-failure": "LLMProviderError",
            "timeout": "ReviewTimeoutError",
            "agent-failure": "RuntimeError",
        }[scenario]

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == expected_status

            assert stored_review.error == expected_error

            assert stored_review.execution_source == "real"

            assert stored_review.provider == "ollama"

            assert stored_review.model == test_settings.default_model

            assert stored_review.token_usage == expected_tokens

            assert stored_review.duration_seconds is not None

            assert stored_review.result is not None

            review_result = stored_review.result

            metadata = review_result["metadata"]
            execution = metadata["execution"]
            budget = execution["budget"]
            chunks = execution["chunks"]

            assert review_result["analysis_mode"] == "rule_based_with_llm_summary"

            assert execution["status"] == expected_status.value

            assert budget["token_limit"] == 1000

            assert budget["tokens_used"] == expected_tokens

            assert budget["tokens_remaining"] == max(
                0,
                1000 - expected_tokens,
            )

            assert budget["generation_attempts"] == generation_count

            assert budget["pending_generations"] == 0

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            if successful:
                assert metadata["complete"] is True

                assert metadata["incomplete_reasons"] == []

                assert chunks["processed_chunks"] == chunk_count

                assert chunks["failed_chunks"] == 0
                assert chunks["pending_chunks"] == 0

                assert budget["successful_generations"] == chunk_count

                assert budget["failed_generations"] == 0

                assert run_agents.await_count == chunk_count

                assert len(stored_findings) == chunk_count

                assert len(stored_executions) == 6

                assert review_result["llm_summary"] is not None

                assert budget["token_budget_exhausted"] is (scenario == "exact-budget")

                assert budget["token_budget_exceeded"] is False

            else:
                assert metadata["complete"] is False

                assert "execution_not_completed" in metadata["incomplete_reasons"]

                assert chunks["processed_chunks"] == 1
                assert chunks["failed_chunks"] == 1
                assert chunks["pending_chunks"] == 1

                assert stored_review.quality_score is None

                assert review_result["findings"] == []
                assert stored_findings == []

                assert generation_count == 2

                assert len(stored_executions) == 6

                if scenario == "agent-failure":
                    assert agent_count == 2

                    assert budget["successful_generations"] == 2

                    assert budget["failed_generations"] == 0

                    failed_agent = next(
                        item for item in stored_executions if item.agent_name == "security"
                    )

                    assert failed_agent.status == "failed"

                    assert failed_agent.error == "RuntimeError"

                else:
                    assert agent_count == 1

                    assert budget["successful_generations"] == 1

                    assert budget["failed_generations"] == 1

                if scenario == "token-overrun":
                    assert budget["token_budget_exceeded"] is True

                    assert "token_budget_exceeded" in metadata["incomplete_reasons"]

                if scenario == "timeout":
                    assert budget["deadline_exhausted"] is True

        # Verify terminal Redis state.

        assert (
            await resources.redis.get(f"review:status:{review_id}")
            == expected_status.value.encode()
        )

        cached_result = await resources.redis.get(f"review:result:{review_id}")

        cached_error = await resources.redis.get(f"review:error:{review_id}")

        if successful:
            assert cached_result is not None

            assert json.loads(cached_result) == review_result

            assert cached_error is None

        else:
            assert cached_result is None

            assert expected_error is not None

            assert cached_error == expected_error.encode()


@pytest.mark.parametrize(
    "scenario",
    [
        "shared-budget",
        "exact-budget",
        "token-overrun",
        "provider-failure",
        "timeout",
        "agent-failure",
    ],
)
def test_structured_execution_limits(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_structured_execution_limits(
            monkeypatch,
            scenario,
        )
    )


async def verify_structured_cancellation(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    async with structured_review_fixture(
        chunk_count=3,
    ) as (resources, job):
        review_id = uuid.UUID(job["review_id"])

        async def cancel_review() -> None:
            async with resources.sessions() as session:
                review = await session.get(
                    Review,
                    review_id,
                    with_for_update=True,
                )

                assert review is not None
                assert review.status == ReviewStatus.running

                review.status = ReviewStatus.cancelled
                review.error = None

                await session.commit()

        generation_count = 0
        agent_count = 0

        async def simulated_generation(
            *args: Any,
            **kwargs: Any,
        ) -> LLMResponse:
            nonlocal generation_count

            generation_count += 1

            kwargs["budget"].consume(100)

            if scenario == "during-generation" and generation_count == 2:
                await cancel_review()

            return LLMResponse(
                text="Synthetic chunk summary",
                usage=LLMUsage(
                    prompt_tokens=70,
                    completion_tokens=30,
                    total_tokens=100,
                ),
            )

        provider.generate.side_effect = simulated_generation

        async def simulated_agents(
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            nonlocal agent_count

            agent_count += 1

            if scenario == "during-agents" and agent_count == 2:
                await cancel_review()

            return (
                [make_finding()],
                AGENT_EXECUTION.copy(),
            )

        run_agents = AsyncMock(side_effect=simulated_agents)

        monkeypatch.setattr(
            worker,
            "run_agents",
            run_agents,
        )

        if scenario == "during-generation":
            job["llm_provider"] = "ollama"

        if scenario == "between-chunks":
            original_checkpoint = worker.check_review_cancellation

            checkpoint_count = 0

            async def cancellation_checkpoint(
                *args: Any,
                **kwargs: Any,
            ) -> None:
                nonlocal checkpoint_count

                checkpoint_count += 1

                if checkpoint_count == 3:
                    await cancel_review()

                await original_checkpoint(
                    *args,
                    **kwargs,
                )

            monkeypatch.setattr(
                worker,
                "check_review_cancellation",
                cancellation_checkpoint,
            )

        if scenario == "before-persistence":
            original_metadata_builder = worker.build_structured_review_metadata

            original_checkpoint = worker.check_review_cancellation

            checkpoint_count = 0

            async def final_checkpoint(
                *args: Any,
                **kwargs: Any,
            ) -> None:
                nonlocal checkpoint_count

                await original_checkpoint(
                    *args,
                    **kwargs,
                )

                checkpoint_count += 1

                if checkpoint_count == 7:
                    await cancel_review()

            monkeypatch.setattr(
                worker,
                "check_review_cancellation",
                final_checkpoint,
            )

            monkeypatch.setattr(
                worker,
                "build_structured_review_metadata",
                original_metadata_builder,
            )

        result = await worker.process_review_job(
            resources.redis,
            job,
        )

        assert result["status"] == "cancelled", result

        expected_processed = 3 if scenario == "before-persistence" else 1

        expected_agent_calls = {
            "between-chunks": 1,
            "during-agents": 2,
            "during-generation": 1,
            "before-persistence": 3,
        }[scenario]

        assert run_agents.await_count == expected_agent_calls

        if scenario == "during-generation":
            assert provider.generate.await_count == 2
        else:
            provider.generate.assert_not_awaited()

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.cancelled

            assert stored_review.error is None
            assert stored_review.quality_score is None

            assert stored_review.duration_seconds is not None
            assert stored_review.result is not None

            review_result = stored_review.result

            assert review_result["findings"] == []
            assert review_result["error"] is None

            metadata = review_result["metadata"]
            execution = metadata["execution"]
            chunks = execution["chunks"]
            budget = execution["budget"]

            assert metadata["complete"] is False

            assert execution["status"] == "cancelled"

            assert "execution_not_completed" in metadata["incomplete_reasons"]

            assert chunks["total_chunks"] == 3

            assert chunks["processed_chunks"] == expected_processed

            assert chunks["failed_chunks"] == 0
            assert chunks["skipped_chunks"] == 0

            assert chunks["pending_chunks"] == 3 - expected_processed

            if scenario == "during-generation":
                assert stored_review.token_usage == 200
                assert budget["tokens_used"] == 200

                assert budget["successful_generations"] == 2

                assert budget["failed_generations"] == 0

            else:
                assert stored_review.token_usage is None
                assert budget["tokens_used"] == 0

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            assert stored_findings == []

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert len(stored_executions) == 6

        assert await resources.redis.get(f"review:status:{review_id}") == b"cancelled"

        assert await resources.redis.get(f"review:result:{review_id}") is None

        assert await resources.redis.get(f"review:error:{review_id}") is None


@pytest.mark.parametrize(
    "scenario",
    [
        "between-chunks",
        "during-agents",
        "during-generation",
        "before-persistence",
    ],
)
def test_structured_cancellation(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_structured_cancellation(
            monkeypatch,
            scenario,
        )
    )


async def verify_duplicate_structured_execution(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    provider = AsyncMock()

    monkeypatch.setattr(
        worker,
        "create_llm_provider",
        lambda *args, **kwargs: provider,
    )

    entered_agents = asyncio.Event()
    release_agents = asyncio.Event()

    async def simulated_agents(
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        entered_agents.set()

        if scenario == "concurrent":
            await release_agents.wait()

        return (
            [make_finding()],
            AGENT_EXECUTION.copy(),
        )

    run_agents = AsyncMock(side_effect=simulated_agents)

    monkeypatch.setattr(
        worker,
        "run_agents",
        run_agents,
    )

    async with structured_review_fixture() as (
        resources,
        job,
    ):
        review_id = uuid.UUID(job["review_id"])

        if scenario == "sequential":
            first_result = await worker.process_review_job(
                resources.redis,
                job,
            )

            assert first_result["status"] == "completed"

            second_result = await worker.process_review_job(
                resources.redis,
                job,
            )

            assert second_result["status"] == "completed"

        elif scenario == "concurrent":
            first_task = asyncio.create_task(
                worker.process_review_job(
                    resources.redis,
                    job,
                )
            )

            try:
                await asyncio.wait_for(
                    entered_agents.wait(),
                    timeout=10,
                )

                duplicate_result = await asyncio.wait_for(
                    worker.process_review_job(
                        resources.redis,
                        job,
                    ),
                    timeout=10,
                )

                assert duplicate_result["status"] == "running"

            finally:
                release_agents.set()

                first_result = await asyncio.wait_for(
                    first_task,
                    timeout=10,
                )

            assert first_result["status"] == "completed"

        else:
            raise ValueError("Unknown duplicate execution scenario")

        # Only the original worker should execute agents.

        run_agents.assert_awaited_once()
        provider.generate.assert_not_awaited()

        async with resources.sessions() as session:
            stored_review = await session.get(
                Review,
                review_id,
            )

            assert stored_review is not None

            assert stored_review.status == ReviewStatus.completed

            assert stored_review.error is None

            assert stored_review.result == first_result["result"]

            stored_findings = list(
                await session.scalars(
                    select(ReviewFinding).where(ReviewFinding.review_id == review_id)
                )
            )

            assert len(stored_findings) == 1
            assert stored_findings[0].line_number == 42

            stored_executions = list(
                await session.scalars(
                    select(AgentExecution).where(AgentExecution.review_id == review_id)
                )
            )

            assert len(stored_executions) == 6

            assert {item.agent_name for item in stored_executions} == set(AGENT_EXECUTION)

        assert await resources.redis.get(f"review:status:{review_id}") == b"completed"

        cached_result = await resources.redis.get(f"review:result:{review_id}")

        assert cached_result is not None

        assert json.loads(cached_result) == first_result["result"]

        assert await resources.redis.get(f"review:error:{review_id}") is None


@pytest.mark.parametrize(
    "scenario",
    ["sequential", "concurrent"],
)
def test_duplicate_structured_execution(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    asyncio.run(
        verify_duplicate_structured_execution(
            monkeypatch,
            scenario,
        )
    )
