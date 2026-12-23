from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from app.ai.limits import (
    estimate_prompt_tokens,
    validate_review_bytes,
    validate_review_size,
)
from app.ai.review_input import StructuredPRReviewInput


class WorkerInputError(ValueError):
    """Raised when a review job contains invalid input."""


@dataclass(frozen=True)
class ManualWorkerInput:
    code: str
    file_path: str | None


@dataclass(frozen=True)
class StructuredWorkerInput:
    review_id: uuid.UUID
    repository_id: uuid.UUID
    pull_request_id: uuid.UUID
    author_id: uuid.UUID
    payload: StructuredPRReviewInput


def parse_job_uuid(
    job: dict[str, Any],
    field_name: str,
) -> uuid.UUID:
    value = job.get(field_name)

    if not isinstance(value, str):
        raise WorkerInputError(f"Missing or invalid {field_name}")

    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise WorkerInputError(f"Invalid {field_name}") from exc


def parse_manual_worker_input(
    job: dict[str, Any],
    max_size_kb: int,
) -> ManualWorkerInput:
    code = job.get("code")

    if not isinstance(code, str) or not code.strip():
        raise WorkerInputError("Manual review requires non-empty code")

    file_path = job.get("file_path")

    if file_path is not None and not isinstance(
        file_path,
        str,
    ):
        raise WorkerInputError("Invalid manual review file path")

    validate_review_size(
        code,
        max_size_kb,
    )

    return ManualWorkerInput(
        code=code,
        file_path=file_path,
    )


def parse_structured_worker_input(
    job: dict[str, Any],
    max_size_kb: int,
    max_chunk_tokens: int = 1500,
    max_chunk_lines: int = 40,
) -> StructuredWorkerInput:
    if max_chunk_tokens <= 0 or max_chunk_lines <= 0:
        raise ValueError("Chunk limits must be positive")

    review_id = parse_job_uuid(
        job,
        "review_id",
    )

    repository_id = parse_job_uuid(
        job,
        "repository_id",
    )

    pull_request_id = parse_job_uuid(
        job,
        "pull_request_id",
    )

    author_id = parse_job_uuid(
        job,
        "author_id",
    )

    if "code" in job or "file_path" in job:
        raise WorkerInputError("Structured jobs cannot contain manual review fields")

    raw_payload = job.get("structured_input")

    if not isinstance(raw_payload, dict):
        raise WorkerInputError("Structured review input is required")

    payload = StructuredPRReviewInput.model_validate(raw_payload)

    validate_review_bytes(
        payload.ingestion.total_patch_bytes,
        max_size_kb,
    )

    total_content_bytes = 0

    for chunk in payload.chunks:
        if len(chunk.lines) > max_chunk_lines:
            raise WorkerInputError("Structured chunk exceeds line limit")

        rendered_chunk = chunk.model_dump_json()

        if estimate_prompt_tokens(rendered_chunk) > max_chunk_tokens:
            raise WorkerInputError("Structured chunk exceeds token estimate limit")

        for line in chunk.lines:
            if "\n" in line.content or "\r" in line.content:
                raise WorkerInputError("Diff line contains embedded line breaks")

            total_content_bytes += len(line.content.encode("utf-8"))

            validate_review_bytes(
                total_content_bytes,
                max_size_kb,
            )

    if total_content_bytes > payload.ingestion.total_patch_bytes:
        raise WorkerInputError("Diff content exceeds reported patch size")

    return StructuredWorkerInput(
        review_id=review_id,
        repository_id=repository_id,
        pull_request_id=pull_request_id,
        author_id=author_id,
        payload=payload,
    )


def parse_worker_input(
    job: dict[str, Any],
    max_size_kb: int,
    max_chunk_tokens: int = 1500,
    max_chunk_lines: int = 40,
) -> ManualWorkerInput | StructuredWorkerInput:
    input_type = job.get(
        "input_type",
        "manual",
    )

    if input_type == "manual":
        if "structured_input" in job:
            raise WorkerInputError("Manual jobs cannot contain structured input")

        return parse_manual_worker_input(
            job,
            max_size_kb,
        )

    if input_type == "github_pr":
        return parse_structured_worker_input(
            job,
            max_size_kb,
            max_chunk_tokens,
            max_chunk_lines,
        )

    raise WorkerInputError("Unsupported review input type")
