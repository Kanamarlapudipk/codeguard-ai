from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Literal

from app.ai.execution_budget import ExecutionBudgetSnapshot
from app.ai.review_input import StructuredPRReviewInput


class ReviewMetadataError(ValueError):
    """Raised when review execution metadata is inconsistent."""


@dataclass(frozen=True)
class ChunkExecutionStats:
    total_chunks: int
    processed_chunks: int = 0
    skipped_chunks: int = 0
    failed_chunks: int = 0

    def __post_init__(self) -> None:
        values = (
            self.total_chunks,
            self.processed_chunks,
            self.skipped_chunks,
            self.failed_chunks,
        )

        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in values
        ):
            raise ReviewMetadataError("Chunk counts must be non-negative integers")

        if self.total_chunks == 0:
            raise ReviewMetadataError("A structured review requires at least one chunk")

        if self.accounted_chunks > self.total_chunks:
            raise ReviewMetadataError("Chunk execution counts exceed total chunks")

    @property
    def accounted_chunks(self) -> int:
        return self.processed_chunks + self.skipped_chunks + self.failed_chunks

    @property
    def pending_chunks(self) -> int:
        return self.total_chunks - self.accounted_chunks

    @property
    def complete(self) -> bool:
        return self.processed_chunks == self.total_chunks

    def to_payload(self) -> dict[str, Any]:
        return {
            "total_chunks": self.total_chunks,
            "processed_chunks": self.processed_chunks,
            "skipped_chunks": self.skipped_chunks,
            "failed_chunks": self.failed_chunks,
            "pending_chunks": self.pending_chunks,
            "complete": self.complete,
        }


@dataclass(frozen=True)
class FindingExecutionStats:
    accepted_findings: int = 0
    rejected_findings: int = 0
    duplicate_findings: int = 0

    def __post_init__(self) -> None:
        values = (
            self.accepted_findings,
            self.rejected_findings,
            self.duplicate_findings,
        )

        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in values
        ):
            raise ReviewMetadataError("Finding counts must be non-negative integers")

    @property
    def total_findings(self) -> int:
        return self.accepted_findings + self.rejected_findings + self.duplicate_findings

    def to_payload(self) -> dict[str, Any]:
        return {
            "total_findings": self.total_findings,
            "accepted_findings": self.accepted_findings,
            "rejected_findings": self.rejected_findings,
            "duplicate_findings": self.duplicate_findings,
        }


def serialize_execution_budget(
    snapshot: ExecutionBudgetSnapshot,
) -> dict[str, Any]:
    counts = (
        snapshot.token_limit,
        snapshot.tokens_used,
        snapshot.tokens_remaining,
        snapshot.generation_attempts,
        snapshot.successful_generations,
        snapshot.failed_generations,
    )

    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
        raise ReviewMetadataError("Invalid execution budget counts")

    if snapshot.token_limit <= 0:
        raise ReviewMetadataError("Token limit must be positive")

    expected_remaining = max(
        0,
        snapshot.token_limit - snapshot.tokens_used,
    )

    if snapshot.tokens_remaining != expected_remaining:
        raise ReviewMetadataError("Inconsistent remaining token count")

    accounted_generations = snapshot.successful_generations + snapshot.failed_generations

    if accounted_generations > snapshot.generation_attempts:
        raise ReviewMetadataError("Inconsistent generation counts")

    if (
        not math.isfinite(snapshot.timeout_seconds)
        or snapshot.timeout_seconds <= 0
        or not math.isfinite(snapshot.remaining_seconds)
        or snapshot.remaining_seconds < 0
        or snapshot.remaining_seconds > snapshot.timeout_seconds
    ):
        raise ReviewMetadataError("Invalid execution deadline metadata")

    return {
        **asdict(snapshot),
        "token_budget_exhausted": (snapshot.tokens_remaining == 0),
        "token_budget_exceeded": (snapshot.tokens_used > snapshot.token_limit),
        "deadline_exhausted": (snapshot.remaining_seconds == 0),
        "pending_generations": (snapshot.generation_attempts - accounted_generations),
    }


def build_structured_review_metadata(
    payload: StructuredPRReviewInput,
    chunk_stats: ChunkExecutionStats,
    finding_stats: FindingExecutionStats,
    budget: ExecutionBudgetSnapshot,
    duration_seconds: float,
    status: Literal[
        "running",
        "completed",
        "failed",
        "cancelled",
    ],
) -> dict[str, Any]:
    if status not in {
        "running",
        "completed",
        "failed",
        "cancelled",
    }:
        raise ReviewMetadataError("Invalid review execution status")

    if (
        isinstance(duration_seconds, bool)
        or not math.isfinite(duration_seconds)
        or duration_seconds < 0
    ):
        raise ReviewMetadataError("Invalid review execution duration")

    if chunk_stats.total_chunks != payload.ingestion.chunk_count:
        raise ReviewMetadataError("Execution chunk count does not match ingestion")

    if status == "completed" and (chunk_stats.pending_chunks > 0 or chunk_stats.failed_chunks > 0):
        raise ReviewMetadataError("Completed review contains pending or failed chunks")

    budget_payload = serialize_execution_budget(budget)

    if status == "completed" and (
        budget_payload["token_budget_exceeded"]
        or budget_payload["pending_generations"] > 0
        or budget.failed_generations > 0
    ):
        raise ReviewMetadataError("Completed review contains invalid generation state")

    complete = (
        status == "completed"
        and payload.ingestion.complete
        and chunk_stats.complete
        and finding_stats.rejected_findings == 0
    )

    incomplete_reasons: list[str] = []

    if status != "completed":
        incomplete_reasons.append("execution_not_completed")

    if not payload.ingestion.complete:
        incomplete_reasons.append("partial_ingestion")

    if chunk_stats.skipped_chunks:
        incomplete_reasons.append("skipped_chunks")

    if chunk_stats.failed_chunks:
        incomplete_reasons.append("failed_chunks")

    if chunk_stats.pending_chunks:
        incomplete_reasons.append("pending_chunks")

    if finding_stats.rejected_findings:
        incomplete_reasons.append("rejected_findings")

    if budget.failed_generations:
        incomplete_reasons.append("failed_generations")

    if budget_payload["token_budget_exceeded"]:
        incomplete_reasons.append("token_budget_exceeded")

    if budget_payload["pending_generations"]:
        incomplete_reasons.append("pending_generations")

    return {
        "schema_version": 1,
        "input_type": "github_pr",
        "repository_name": payload.repository_name,
        "pull_number": payload.pull_number,
        "head_sha": payload.head_sha,
        "base_sha": payload.base_sha,
        "ingestion": payload.ingestion.model_dump(mode="json"),
        "execution": {
            "status": status,
            "duration_seconds": round(
                duration_seconds,
                6,
            ),
            "chunks": chunk_stats.to_payload(),
            "findings": finding_stats.to_payload(),
            "budget": budget_payload,
        },
        "complete": complete,
        "incomplete_reasons": incomplete_reasons,
    }
