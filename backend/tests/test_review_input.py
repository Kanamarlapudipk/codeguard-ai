from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app.ai.review_input import (
    ReviewChunk,
    ReviewDiffLine,
    StructuredPRReviewInput,
)


def make_payload() -> dict[str, Any]:
    return {
        "input_type": "github_pr",
        "repository_name": "personal-owner/demo",
        "pull_number": 7,
        "head_sha": "head-sha",
        "base_sha": "base-sha",
        "chunks": [
            {
                "file_path": "src/main.py",
                "language": "python",
                "chunk_index": 0,
                "lines": [
                    {
                        "kind": "added",
                        "old_line": None,
                        "new_line": 10,
                        "content": "print('hello')",
                    }
                ],
            }
        ],
        "ingestion": {
            "total_files": 1,
            "accepted_files": 1,
            "truncated_files": 0,
            "total_patch_bytes": 100,
            "complete": True,
            "skipped_files": [],
            "chunk_count": 1,
        },
    }


def test_valid_structured_payload() -> None:
    payload = make_payload()
    result = StructuredPRReviewInput.model_validate(payload)

    assert result.repository_name == "personal-owner/demo"
    assert result.pull_number == 7
    assert result.ingestion.complete is True
    assert len(result.chunks) == 1


def test_payload_round_trip() -> None:
    payload = make_payload()
    result = StructuredPRReviewInput.model_validate(payload)

    assert result.model_dump(mode="json") == payload


@pytest.mark.parametrize(
    ("kind", "old_line", "new_line"),
    [
        ("added", None, 10),
        ("removed", 10, None),
        ("context", 10, 11),
    ],
)
def test_valid_line_mapping(
    kind: str,
    old_line: int | None,
    new_line: int | None,
) -> None:
    result = ReviewDiffLine.model_validate(
        {
            "kind": kind,
            "old_line": old_line,
            "new_line": new_line,
            "content": "example",
        }
    )

    assert result.kind == kind


@pytest.mark.parametrize(
    ("kind", "old_line", "new_line"),
    [
        ("added", 5, 10),
        ("added", None, None),
        ("removed", 5, 10),
        ("removed", None, None),
        ("context", None, 10),
        ("context", 10, None),
        ("added", None, 0),
        ("removed", -1, None),
        ("unknown", 1, 1),
    ],
)
def test_invalid_line_mapping(
    kind: str,
    old_line: int | None,
    new_line: int | None,
) -> None:
    with pytest.raises(ValidationError):
        ReviewDiffLine.model_validate(
            {
                "kind": kind,
                "old_line": old_line,
                "new_line": new_line,
                "content": "example",
            }
        )


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/etc/passwd",
        "C:/Windows/file.py",
        "../secret.py",
        "src/../secret.py",
        "src//main.py",
        "./main.py",
        "src\\..\\secret.py",
        "file\x00.py",
        "   ",
    ],
)
def test_invalid_file_path(path: str) -> None:
    chunk = make_payload()["chunks"][0]
    chunk["file_path"] = path

    with pytest.raises(ValidationError):
        ReviewChunk.model_validate(chunk)


def test_empty_chunk_lines() -> None:
    chunk = make_payload()["chunks"][0]
    chunk["lines"] = []

    with pytest.raises(ValidationError):
        ReviewChunk.model_validate(chunk)


def test_empty_chunks() -> None:
    payload = make_payload()
    payload["chunks"] = []

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_duplicate_chunk_indexes() -> None:
    payload = make_payload()

    payload["chunks"].append(payload["chunks"][0].copy())
    payload["ingestion"]["chunk_count"] = 2

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_missing_chunk_index() -> None:
    payload = make_payload()
    payload["chunks"][0]["chunk_index"] = 2

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_valid_multiple_chunks() -> None:
    payload = make_payload()

    second = payload["chunks"][0].copy()
    second["chunk_index"] = 1

    payload["chunks"].append(second)
    payload["ingestion"]["chunk_count"] = 2

    result = StructuredPRReviewInput.model_validate(payload)

    assert len(result.chunks) == 2


def test_inconsistent_chunk_count() -> None:
    payload = make_payload()
    payload["ingestion"]["chunk_count"] = 5

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_inconsistent_total_files() -> None:
    payload = make_payload()
    payload["ingestion"]["total_files"] = 5

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_inconsistent_accepted_files() -> None:
    payload = make_payload()
    payload["ingestion"]["total_files"] = 2
    payload["ingestion"]["accepted_files"] = 2

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_invalid_truncated_count() -> None:
    payload = make_payload()
    payload["ingestion"]["truncated_files"] = 2

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_inconsistent_completeness() -> None:
    payload = make_payload()
    payload["ingestion"]["complete"] = False

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_valid_incomplete_review() -> None:
    payload = make_payload()

    payload["ingestion"]["total_files"] = 2
    payload["ingestion"]["complete"] = False
    payload["ingestion"]["skipped_files"] = [
        {
            "path": "package-lock.json",
            "reason": "excluded_file",
        }
    ]

    result = StructuredPRReviewInput.model_validate(payload)

    assert result.ingestion.complete is False
    assert len(result.ingestion.skipped_files) == 1


def test_valid_truncated_review() -> None:
    payload = make_payload()

    payload["ingestion"]["truncated_files"] = 1
    payload["ingestion"]["complete"] = False

    result = StructuredPRReviewInput.model_validate(payload)

    assert result.ingestion.truncated_files == 1


def test_unexpected_payload_field() -> None:
    payload = make_payload()
    payload["unexpected"] = True

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_unexpected_chunk_field() -> None:
    payload = make_payload()
    payload["chunks"][0]["unexpected"] = True

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


@pytest.mark.parametrize("number", ["7", True, 0, -1])
def test_invalid_pull_number(number: Any) -> None:
    payload = make_payload()
    payload["pull_number"] = number

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


@pytest.mark.parametrize(
    "name",
    ["demo", "owner/repo/extra", "/demo", "owner/ "],
)
def test_invalid_repository_name(name: str) -> None:
    payload = make_payload()
    payload["repository_name"] = name

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_invalid_input_type() -> None:
    payload = make_payload()
    payload["input_type"] = "manual"

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_missing_head_sha() -> None:
    payload = make_payload()
    payload["head_sha"] = ""

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)


def test_invalid_skipped_file_reason() -> None:
    payload = make_payload()

    payload["ingestion"]["total_files"] = 2
    payload["ingestion"]["complete"] = False
    payload["ingestion"]["skipped_files"] = [
        {
            "path": "example.py",
            "reason": "unknown_reason",
        }
    ]

    with pytest.raises(ValidationError):
        StructuredPRReviewInput.model_validate(payload)
