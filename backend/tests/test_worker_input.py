from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from app.ai.limits import ReviewSizeLimitError
from app.ai.worker_input import (
    ManualWorkerInput,
    StructuredWorkerInput,
    WorkerInputError,
    parse_worker_input,
)


def make_structured_job() -> dict[str, Any]:
    return {
        "job_id": str(uuid.uuid4()),
        "review_id": str(uuid.uuid4()),
        "repository_id": str(uuid.uuid4()),
        "pull_request_id": str(uuid.uuid4()),
        "author_id": str(uuid.uuid4()),
        "input_type": "github_pr",
        "structured_input": {
            "input_type": "github_pr",
            "repository_name": "owner/repository",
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
                            "kind": "context",
                            "old_line": 10,
                            "new_line": 10,
                            "content": "def divide(a, b):",
                        },
                        {
                            "kind": "removed",
                            "old_line": 11,
                            "new_line": None,
                            "content": "    return 0",
                        },
                        {
                            "kind": "added",
                            "old_line": None,
                            "new_line": 11,
                            "content": "    return a / b",
                        },
                    ],
                }
            ],
            "ingestion": {
                "total_files": 1,
                "accepted_files": 1,
                "truncated_files": 0,
                "total_patch_bytes": 256,
                "complete": True,
                "skipped_files": [],
                "chunk_count": 1,
            },
        },
    }


def test_accepts_legacy_manual_job() -> None:
    result = parse_worker_input(
        {
            "code": "print('hello')",
            "file_path": "main.py",
        },
        max_size_kb=512,
    )

    assert isinstance(result, ManualWorkerInput)
    assert result.code == "print('hello')"
    assert result.file_path == "main.py"


def test_accepts_explicit_manual_job() -> None:
    result = parse_worker_input(
        {
            "input_type": "manual",
            "code": "return True",
        },
        max_size_kb=512,
    )

    assert isinstance(result, ManualWorkerInput)
    assert result.file_path is None


@pytest.mark.parametrize(
    "code",
    [None, "", "   ", 123, [], {}],
)
def test_rejects_invalid_manual_code(
    code: Any,
) -> None:
    with pytest.raises(WorkerInputError):
        parse_worker_input(
            {"code": code},
            max_size_kb=512,
        )


def test_rejects_invalid_manual_file_path() -> None:
    with pytest.raises(WorkerInputError):
        parse_worker_input(
            {
                "code": "return True",
                "file_path": 123,
            },
            max_size_kb=512,
        )


def test_rejects_oversized_manual_input() -> None:
    with pytest.raises(ReviewSizeLimitError):
        parse_worker_input(
            {"code": "x" * 1025},
            max_size_kb=1,
        )


def test_manual_size_uses_utf8_bytes() -> None:
    with pytest.raises(ReviewSizeLimitError):
        parse_worker_input(
            {"code": "é" * 513},
            max_size_kb=1,
        )


def test_accepts_manual_size_boundary() -> None:
    result = parse_worker_input(
        {"code": "x" * 1024},
        max_size_kb=1,
    )

    assert isinstance(result, ManualWorkerInput)


def test_rejects_mixed_manual_input() -> None:
    with pytest.raises(WorkerInputError):
        parse_worker_input(
            {
                "input_type": "manual",
                "code": "return True",
                "structured_input": {},
            },
            max_size_kb=512,
        )


@pytest.mark.parametrize(
    "input_type",
    ["unknown", "repository", "", None, 123],
)
def test_rejects_unsupported_input_type(
    input_type: Any,
) -> None:
    with pytest.raises(WorkerInputError):
        parse_worker_input(
            {"input_type": input_type},
            max_size_kb=512,
        )


def test_accepts_valid_structured_job() -> None:
    job = make_structured_job()

    result = parse_worker_input(
        job,
        max_size_kb=512,
    )

    assert isinstance(result, StructuredWorkerInput)

    assert result.review_id == uuid.UUID(job["review_id"])
    assert result.repository_id == uuid.UUID(job["repository_id"])
    assert result.pull_request_id == uuid.UUID(job["pull_request_id"])
    assert result.author_id == uuid.UUID(job["author_id"])

    assert result.payload.repository_name == "owner/repository"
    assert result.payload.pull_number == 2
    assert result.payload.ingestion.complete is True
    assert len(result.payload.chunks) == 1


def test_preserves_original_line_mapping() -> None:
    result = parse_worker_input(
        make_structured_job(),
        max_size_kb=512,
    )

    assert isinstance(result, StructuredWorkerInput)

    chunk = result.payload.chunks[0]

    assert chunk.file_path == "src/calculator.py"
    assert chunk.language == "python"
    assert chunk.chunk_index == 0

    context, removed, added = chunk.lines

    assert context.old_line == 10
    assert context.new_line == 10

    assert removed.old_line == 11
    assert removed.new_line is None

    assert added.old_line is None
    assert added.new_line == 11


@pytest.mark.parametrize(
    "field",
    [
        "review_id",
        "repository_id",
        "pull_request_id",
        "author_id",
    ],
)
def test_rejects_missing_structured_uuid(
    field: str,
) -> None:
    job = make_structured_job()
    del job[field]

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


@pytest.mark.parametrize(
    "field",
    [
        "review_id",
        "repository_id",
        "pull_request_id",
        "author_id",
    ],
)
def test_rejects_invalid_structured_uuid(
    field: str,
) -> None:
    job = make_structured_job()
    job[field] = "not-a-uuid"

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


@pytest.mark.parametrize(
    "value",
    [None, 123, [], {}],
)
def test_rejects_non_string_uuid(
    value: Any,
) -> None:
    job = make_structured_job()
    job["review_id"] = value

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


@pytest.mark.parametrize(
    "field",
    ["code", "file_path"],
)
def test_rejects_mixed_structured_job(
    field: str,
) -> None:
    job = make_structured_job()
    job[field] = None

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_missing_structured_payload() -> None:
    job = make_structured_job()
    del job["structured_input"]

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


@pytest.mark.parametrize(
    "payload",
    [None, "", [], 123],
)
def test_rejects_non_object_structured_payload(
    payload: Any,
) -> None:
    job = make_structured_job()
    job["structured_input"] = payload

    with pytest.raises(WorkerInputError):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_invalid_structured_schema() -> None:
    job = make_structured_job()
    job["structured_input"]["unexpected_field"] = True

    with pytest.raises(ValidationError):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_invalid_line_mapping() -> None:
    job = make_structured_job()

    job["structured_input"]["chunks"][0]["lines"][2]["new_line"] = None

    with pytest.raises(ValidationError):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_unsafe_file_path() -> None:
    job = make_structured_job()

    job["structured_input"]["chunks"][0]["file_path"] = "../outside.py"

    with pytest.raises(ValidationError):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_reported_patch_size_limit() -> None:
    job = make_structured_job()

    job["structured_input"]["ingestion"]["total_patch_bytes"] = 1025

    with pytest.raises(ReviewSizeLimitError):
        parse_worker_input(job, max_size_kb=1)


def test_rejects_underreported_patch_size() -> None:
    job = make_structured_job()

    job["structured_input"]["ingestion"]["total_patch_bytes"] = 1

    with pytest.raises(
        WorkerInputError,
        match="reported patch size",
    ):
        parse_worker_input(job, max_size_kb=512)


def test_rejects_actual_content_size_limit() -> None:
    job = make_structured_job()
    payload = job["structured_input"]

    payload["ingestion"]["total_patch_bytes"] = 1024
    payload["chunks"][0]["lines"][0]["content"] = "x" * 1025

    with pytest.raises(ReviewSizeLimitError):
        parse_worker_input(
            job,
            max_size_kb=1,
            max_chunk_tokens=4096,
        )


def test_rejects_chunk_line_limit() -> None:
    with pytest.raises(
        WorkerInputError,
        match="line limit",
    ):
        parse_worker_input(
            make_structured_job(),
            max_size_kb=512,
            max_chunk_lines=2,
        )


def test_rejects_chunk_token_limit() -> None:
    with pytest.raises(
        WorkerInputError,
        match="token estimate limit",
    ):
        parse_worker_input(
            make_structured_job(),
            max_size_kb=512,
            max_chunk_tokens=100,
        )


@pytest.mark.parametrize(
    "content",
    [
        "first\nsecond",
        "first\rsecond",
        "first\r\nsecond",
    ],
)
def test_rejects_embedded_line_breaks(
    content: str,
) -> None:
    job = make_structured_job()

    job["structured_input"]["chunks"][0]["lines"][0]["content"] = content

    with pytest.raises(
        WorkerInputError,
        match="embedded line breaks",
    ):
        parse_worker_input(job, max_size_kb=512)


@pytest.mark.parametrize(
    ("max_tokens", "max_lines"),
    [
        (0, 40),
        (-1, 40),
        (1500, 0),
        (1500, -1),
    ],
)
def test_rejects_invalid_chunk_configuration(
    max_tokens: int,
    max_lines: int,
) -> None:
    with pytest.raises(ValueError):
        parse_worker_input(
            make_structured_job(),
            max_size_kb=512,
            max_chunk_tokens=max_tokens,
            max_chunk_lines=max_lines,
        )


def test_accepts_partial_ingestion() -> None:
    job = make_structured_job()

    job["structured_input"]["ingestion"].update(
        {
            "total_files": 2,
            "accepted_files": 1,
            "truncated_files": 1,
            "complete": False,
            "skipped_files": [
                {
                    "path": "package-lock.json",
                    "reason": "excluded_file",
                }
            ],
        }
    )

    result = parse_worker_input(
        job,
        max_size_kb=512,
    )

    assert isinstance(result, StructuredWorkerInput)
    assert result.payload.ingestion.complete is False
    assert result.payload.ingestion.truncated_files == 1
    assert len(result.payload.ingestion.skipped_files) == 1


def test_preserves_multiple_chunks() -> None:
    job = make_structured_job()
    payload = job["structured_input"]

    payload["chunks"].append(
        {
            "file_path": "src/calculator.py",
            "language": "python",
            "chunk_index": 1,
            "lines": [
                {
                    "kind": "added",
                    "old_line": None,
                    "new_line": 25,
                    "content": "result = divide(10, 2)",
                }
            ],
        }
    )

    payload["ingestion"]["chunk_count"] = 2

    result = parse_worker_input(
        job,
        max_size_kb=512,
    )

    assert isinstance(result, StructuredWorkerInput)
    assert len(result.payload.chunks) == 2
    assert result.payload.chunks[1].chunk_index == 1
    assert result.payload.chunks[1].lines[0].new_line == 25
