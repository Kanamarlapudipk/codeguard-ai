from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from app.ai.execution_budget import ExecutionBudgetSnapshot
from app.ai.review_input import StructuredPRReviewInput
from app.ai.review_metadata import (
    ChunkExecutionStats,
    FindingExecutionStats,
    ReviewMetadataError,
    build_structured_review_metadata,
    serialize_execution_budget,
)


def make_payload(
    partial: bool = False,
) -> StructuredPRReviewInput:
    return StructuredPRReviewInput.model_validate(
        {
            "input_type": "github_pr",
            "repository_name": "developer/example",
            "pull_number": 2,
            "head_sha": "a" * 40,
            "base_sha": "b" * 40,
            "chunks": [
                {
                    "file_path": "src/calculator.py",
                    "language": "python",
                    "chunk_index": 0,
                    "lines": [
                        {
                            "kind": "added",
                            "old_line": None,
                            "new_line": 10,
                            "content": "return a / b",
                        }
                    ],
                },
                {
                    "file_path": "src/calculator.py",
                    "language": "python",
                    "chunk_index": 1,
                    "lines": [
                        {
                            "kind": "added",
                            "old_line": None,
                            "new_line": 20,
                            "content": "return a + b",
                        }
                    ],
                },
            ],
            "ingestion": {
                "total_files": 2 if partial else 1,
                "accepted_files": 1,
                "truncated_files": 0,
                "total_patch_bytes": 200,
                "complete": not partial,
                "skipped_files": (
                    [
                        {
                            "path": "package-lock.json",
                            "reason": "excluded_file",
                        }
                    ]
                    if partial
                    else []
                ),
                "chunk_count": 2,
            },
        }
    )


def make_budget(
    **overrides: Any,
) -> ExecutionBudgetSnapshot:
    snapshot = ExecutionBudgetSnapshot(
        token_limit=8000,
        tokens_used=1200,
        tokens_remaining=6800,
        timeout_seconds=300.0,
        remaining_seconds=250.0,
        generation_attempts=2,
        successful_generations=2,
        failed_generations=0,
    )

    return replace(snapshot, **overrides)


def make_metadata(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "payload": make_payload(),
        "chunk_stats": ChunkExecutionStats(
            total_chunks=2,
            processed_chunks=2,
        ),
        "finding_stats": FindingExecutionStats(
            accepted_findings=3,
        ),
        "budget": make_budget(),
        "duration_seconds": 50.0,
        "status": "completed",
    }

    values.update(overrides)

    return build_structured_review_metadata(**values)


# Chunk execution statistics


def test_initial_chunk_statistics() -> None:
    stats = ChunkExecutionStats(total_chunks=5)

    assert stats.accounted_chunks == 0
    assert stats.pending_chunks == 5
    assert stats.complete is False


def test_completed_chunk_statistics() -> None:
    stats = ChunkExecutionStats(
        total_chunks=5,
        processed_chunks=5,
    )

    assert stats.accounted_chunks == 5
    assert stats.pending_chunks == 0
    assert stats.complete is True


def test_mixed_chunk_statistics() -> None:
    stats = ChunkExecutionStats(
        total_chunks=10,
        processed_chunks=4,
        skipped_chunks=2,
        failed_chunks=1,
    )

    assert stats.accounted_chunks == 7
    assert stats.pending_chunks == 3
    assert stats.complete is False


def test_chunk_statistics_payload() -> None:
    stats = ChunkExecutionStats(
        total_chunks=4,
        processed_chunks=2,
        skipped_chunks=1,
        failed_chunks=1,
    )

    assert stats.to_payload() == {
        "total_chunks": 4,
        "processed_chunks": 2,
        "skipped_chunks": 1,
        "failed_chunks": 1,
        "pending_chunks": 0,
        "complete": False,
    }


@pytest.mark.parametrize(
    "field",
    [
        "total_chunks",
        "processed_chunks",
        "skipped_chunks",
        "failed_chunks",
    ],
)
@pytest.mark.parametrize(
    "value",
    [-1, True, False, 1.5, "2", None],
)
def test_rejects_invalid_chunk_counts(
    field: str,
    value: Any,
) -> None:
    values: dict[str, Any] = {
        "total_chunks": 5,
        "processed_chunks": 0,
        "skipped_chunks": 0,
        "failed_chunks": 0,
    }

    values[field] = value

    with pytest.raises(
        ReviewMetadataError,
        match="non-negative integers",
    ):
        ChunkExecutionStats(**values)


def test_rejects_zero_total_chunks() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="at least one chunk",
    ):
        ChunkExecutionStats(total_chunks=0)


def test_rejects_excess_chunk_counts() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="exceed total chunks",
    ):
        ChunkExecutionStats(
            total_chunks=2,
            processed_chunks=2,
            skipped_chunks=1,
        )


# Finding execution statistics


def test_initial_finding_statistics() -> None:
    stats = FindingExecutionStats()

    assert stats.total_findings == 0


def test_finding_statistics_payload() -> None:
    stats = FindingExecutionStats(
        accepted_findings=5,
        rejected_findings=2,
        duplicate_findings=3,
    )

    assert stats.total_findings == 10

    assert stats.to_payload() == {
        "total_findings": 10,
        "accepted_findings": 5,
        "rejected_findings": 2,
        "duplicate_findings": 3,
    }


@pytest.mark.parametrize(
    "field",
    [
        "accepted_findings",
        "rejected_findings",
        "duplicate_findings",
    ],
)
@pytest.mark.parametrize(
    "value",
    [-1, True, False, 1.5, "2", None],
)
def test_rejects_invalid_finding_counts(
    field: str,
    value: Any,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="non-negative integers",
    ):
        FindingExecutionStats(**{field: value})


# Execution budget serialization


def test_serializes_execution_budget() -> None:
    result = serialize_execution_budget(make_budget())

    assert result["token_limit"] == 8000
    assert result["tokens_used"] == 1200
    assert result["tokens_remaining"] == 6800
    assert result["generation_attempts"] == 2
    assert result["successful_generations"] == 2
    assert result["failed_generations"] == 0
    assert result["pending_generations"] == 0
    assert result["token_budget_exhausted"] is False
    assert result["token_budget_exceeded"] is False
    assert result["deadline_exhausted"] is False


def test_detects_exhausted_token_budget() -> None:
    result = serialize_execution_budget(
        make_budget(
            tokens_used=8000,
            tokens_remaining=0,
        )
    )

    assert result["token_budget_exhausted"] is True
    assert result["token_budget_exceeded"] is False


def test_detects_exceeded_token_budget() -> None:
    result = serialize_execution_budget(
        make_budget(
            tokens_used=8100,
            tokens_remaining=0,
        )
    )

    assert result["token_budget_exhausted"] is True
    assert result["token_budget_exceeded"] is True


def test_detects_exhausted_deadline() -> None:
    result = serialize_execution_budget(make_budget(remaining_seconds=0.0))

    assert result["deadline_exhausted"] is True


def test_detects_pending_generations() -> None:
    result = serialize_execution_budget(
        make_budget(
            generation_attempts=4,
            successful_generations=2,
            failed_generations=1,
        )
    )

    assert result["pending_generations"] == 1


@pytest.mark.parametrize(
    "field",
    [
        "token_limit",
        "tokens_used",
        "tokens_remaining",
        "generation_attempts",
        "successful_generations",
        "failed_generations",
    ],
)
@pytest.mark.parametrize(
    "value",
    [-1, True, 1.5, "2", None],
)
def test_rejects_invalid_budget_counts(
    field: str,
    value: Any,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Invalid execution budget counts",
    ):
        serialize_execution_budget(make_budget(**{field: value}))


def test_rejects_zero_token_limit() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Token limit must be positive",
    ):
        serialize_execution_budget(make_budget(token_limit=0))


def test_rejects_inconsistent_remaining_tokens() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Inconsistent remaining token count",
    ):
        serialize_execution_budget(make_budget(tokens_remaining=999))


def test_rejects_inconsistent_generation_counts() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Inconsistent generation counts",
    ):
        serialize_execution_budget(
            make_budget(
                generation_attempts=1,
                successful_generations=2,
            )
        )


@pytest.mark.parametrize(
    "timeout_seconds",
    [0.0, -1.0, float("inf"), float("nan")],
)
def test_rejects_invalid_timeout_metadata(
    timeout_seconds: float,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Invalid execution deadline metadata",
    ):
        serialize_execution_budget(
            make_budget(
                timeout_seconds=timeout_seconds,
            )
        )


@pytest.mark.parametrize(
    "remaining_seconds",
    [-1.0, 301.0, float("inf"), float("nan")],
)
def test_rejects_invalid_remaining_time(
    remaining_seconds: float,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Invalid execution deadline metadata",
    ):
        serialize_execution_budget(
            make_budget(
                remaining_seconds=remaining_seconds,
            )
        )


# Structured review metadata


def test_builds_complete_review_metadata() -> None:
    result = make_metadata()

    assert result["schema_version"] == 1
    assert result["input_type"] == "github_pr"
    assert result["repository_name"] == "developer/example"
    assert result["pull_number"] == 2
    assert result["head_sha"] == "a" * 40
    assert result["base_sha"] == "b" * 40
    assert result["complete"] is True
    assert result["incomplete_reasons"] == []


def test_preserves_ingestion_metadata() -> None:
    payload = make_payload()

    result = make_metadata(payload=payload)

    assert result["ingestion"] == (payload.ingestion.model_dump(mode="json"))


def test_preserves_execution_statistics() -> None:
    result = make_metadata()

    execution = result["execution"]

    assert execution["status"] == "completed"
    assert execution["duration_seconds"] == 50.0
    assert execution["chunks"]["processed_chunks"] == 2
    assert execution["findings"]["accepted_findings"] == 3
    assert execution["budget"]["tokens_used"] == 1200


def test_rounds_execution_duration() -> None:
    result = make_metadata(duration_seconds=12.123456789)

    assert result["execution"]["duration_seconds"] == 12.123457


def test_accepts_zero_execution_duration() -> None:
    result = make_metadata(duration_seconds=0.0)

    assert result["execution"]["duration_seconds"] == 0.0


@pytest.mark.parametrize(
    "duration",
    [-1.0, float("inf"), float("nan"), True, False],
)
def test_rejects_invalid_execution_duration(
    duration: Any,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Invalid review execution duration",
    ):
        make_metadata(duration_seconds=duration)


@pytest.mark.parametrize(
    "status",
    ["pending", "unknown", "", "COMPLETED"],
)
def test_rejects_invalid_execution_status(
    status: str,
) -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="Invalid review execution status",
    ):
        make_metadata(status=status)


def test_rejects_mismatched_chunk_count() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="does not match ingestion",
    ):
        make_metadata(
            chunk_stats=ChunkExecutionStats(
                total_chunks=3,
                processed_chunks=3,
            )
        )


def test_rejects_completed_review_with_pending_chunks() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="pending or failed chunks",
    ):
        make_metadata(
            chunk_stats=ChunkExecutionStats(
                total_chunks=2,
                processed_chunks=1,
            )
        )


def test_rejects_completed_review_with_failed_chunks() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="pending or failed chunks",
    ):
        make_metadata(
            chunk_stats=ChunkExecutionStats(
                total_chunks=2,
                processed_chunks=1,
                failed_chunks=1,
            )
        )


def test_rejects_completed_review_with_exceeded_budget() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="invalid generation state",
    ):
        make_metadata(
            budget=make_budget(
                tokens_used=8100,
                tokens_remaining=0,
            )
        )


def test_rejects_completed_review_with_pending_generations() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="invalid generation state",
    ):
        make_metadata(
            budget=make_budget(
                generation_attempts=3,
            )
        )


def test_rejects_completed_review_with_failed_generations() -> None:
    with pytest.raises(
        ReviewMetadataError,
        match="invalid generation state",
    ):
        make_metadata(
            budget=make_budget(
                successful_generations=1,
                failed_generations=1,
            )
        )


def test_marks_partial_ingestion_incomplete() -> None:
    result = make_metadata(payload=make_payload(partial=True))

    assert result["complete"] is False
    assert "partial_ingestion" in result["incomplete_reasons"]

    assert result["ingestion"]["skipped_files"] == [
        {
            "path": "package-lock.json",
            "reason": "excluded_file",
        }
    ]


def test_marks_skipped_chunks_incomplete() -> None:
    result = make_metadata(
        chunk_stats=ChunkExecutionStats(
            total_chunks=2,
            processed_chunks=1,
            skipped_chunks=1,
        )
    )

    assert result["complete"] is False
    assert "skipped_chunks" in result["incomplete_reasons"]


def test_marks_rejected_findings_incomplete() -> None:
    result = make_metadata(
        finding_stats=FindingExecutionStats(
            accepted_findings=3,
            rejected_findings=1,
        )
    )

    assert result["complete"] is False
    assert "rejected_findings" in result["incomplete_reasons"]


def test_duplicates_do_not_make_review_incomplete() -> None:
    result = make_metadata(
        finding_stats=FindingExecutionStats(
            accepted_findings=3,
            duplicate_findings=2,
        )
    )

    assert result["complete"] is True
    assert result["incomplete_reasons"] == []


def test_zero_findings_can_be_complete() -> None:
    result = make_metadata(finding_stats=FindingExecutionStats())

    assert result["complete"] is True


@pytest.mark.parametrize(
    "status",
    ["running", "failed", "cancelled"],
)
def test_noncompleted_execution_is_incomplete(
    status: str,
) -> None:
    result = make_metadata(status=status)

    assert result["complete"] is False

    assert "execution_not_completed" in result["incomplete_reasons"]


def test_preserves_failed_chunk_metadata() -> None:
    result = make_metadata(
        status="failed",
        chunk_stats=ChunkExecutionStats(
            total_chunks=2,
            processed_chunks=1,
            failed_chunks=1,
        ),
    )

    assert result["complete"] is False
    assert "failed_chunks" in result["incomplete_reasons"]


def test_preserves_pending_chunk_metadata() -> None:
    result = make_metadata(
        status="running",
        chunk_stats=ChunkExecutionStats(
            total_chunks=2,
            processed_chunks=1,
        ),
    )

    assert "pending_chunks" in result["incomplete_reasons"]


def test_preserves_failed_generation_metadata() -> None:
    result = make_metadata(
        status="failed",
        budget=make_budget(
            successful_generations=1,
            failed_generations=1,
        ),
    )

    assert "failed_generations" in result["incomplete_reasons"]


def test_preserves_exceeded_budget_metadata() -> None:
    result = make_metadata(
        status="failed",
        budget=make_budget(
            tokens_used=8100,
            tokens_remaining=0,
        ),
    )

    assert "token_budget_exceeded" in result["incomplete_reasons"]

    assert result["execution"]["budget"]["tokens_used"] == 8100


def test_preserves_pending_generation_metadata() -> None:
    result = make_metadata(
        status="running",
        budget=make_budget(
            generation_attempts=3,
        ),
    )

    assert "pending_generations" in result["incomplete_reasons"]


def test_records_multiple_incomplete_reasons() -> None:
    result = make_metadata(
        status="failed",
        payload=make_payload(partial=True),
        chunk_stats=ChunkExecutionStats(
            total_chunks=2,
            failed_chunks=1,
        ),
        finding_stats=FindingExecutionStats(
            rejected_findings=1,
        ),
        budget=make_budget(
            tokens_used=8100,
            tokens_remaining=0,
            successful_generations=1,
            failed_generations=1,
        ),
    )

    assert result["complete"] is False

    assert set(result["incomplete_reasons"]) == {
        "execution_not_completed",
        "partial_ingestion",
        "failed_chunks",
        "pending_chunks",
        "rejected_findings",
        "failed_generations",
        "token_budget_exceeded",
    }


def test_metadata_is_json_serializable() -> None:
    result = make_metadata()

    serialized = json.dumps(
        result,
        allow_nan=False,
    )

    assert json.loads(serialized) == result


def test_metadata_does_not_include_raw_code() -> None:
    result = make_metadata()

    serialized = json.dumps(result)

    assert "return a / b" not in serialized
    assert "return a + b" not in serialized
    assert "chunks" not in result


def test_metadata_does_not_mutate_input() -> None:
    payload = make_payload()
    original = payload.model_dump(mode="json")

    make_metadata(payload=payload)

    assert payload.model_dump(mode="json") == original


def test_metadata_is_deterministic() -> None:
    assert make_metadata() == make_metadata()
