from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReviewInputModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )


class ReviewDiffLine(ReviewInputModel):
    kind: Literal["added", "removed", "context"]
    old_line: int | None = Field(default=None, ge=1)
    new_line: int | None = Field(default=None, ge=1)
    content: str

    @model_validator(mode="after")
    def validate_line_mapping(self) -> Self:
        if self.kind == "added":
            if self.old_line is not None or self.new_line is None:
                raise ValueError("Invalid added line mapping")

        elif self.kind == "removed":
            if self.old_line is None or self.new_line is not None:
                raise ValueError("Invalid removed line mapping")

        elif self.old_line is None or self.new_line is None:
            raise ValueError("Invalid context line mapping")

        return self


class ReviewChunk(ReviewInputModel):
    file_path: str = Field(min_length=1, max_length=1024)
    language: str | None = None
    chunk_index: int = Field(ge=0)
    lines: list[ReviewDiffLine] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_path(self) -> Self:
        normalized = self.file_path.replace("\\", "/")

        if (
            not normalized.strip()
            or normalized.startswith("/")
            or ":" in normalized
            or "\x00" in normalized
            or any(part in {"", ".", ".."} for part in normalized.split("/"))
        ):
            raise ValueError("Invalid repository-relative file path")

        return self


class SkippedReviewFile(ReviewInputModel):
    path: str = Field(min_length=1)
    reason: Literal[
        "missing_filename",
        "excluded_file",
        "missing_patch",
        "file_size_limit",
        "invalid_or_empty_diff",
    ]


class ReviewIngestion(ReviewInputModel):
    total_files: int = Field(ge=1)
    accepted_files: int = Field(ge=1)
    truncated_files: int = Field(ge=0)
    total_patch_bytes: int = Field(gt=0)
    complete: bool
    skipped_files: list[SkippedReviewFile]
    chunk_count: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.accepted_files + len(self.skipped_files) != self.total_files:
            raise ValueError("Inconsistent ingestion file counts")

        if self.truncated_files > self.accepted_files:
            raise ValueError("Invalid truncated file count")

        expected_complete = (
            self.accepted_files == self.total_files
            and not self.skipped_files
            and self.truncated_files == 0
        )

        if self.complete != expected_complete:
            raise ValueError("Inconsistent ingestion completeness")

        return self


class StructuredPRReviewInput(ReviewInputModel):
    input_type: Literal["github_pr"]
    repository_name: str = Field(min_length=3, max_length=512)
    pull_number: int = Field(gt=0)
    head_sha: str = Field(min_length=1, max_length=64)
    base_sha: str = Field(min_length=1, max_length=64)
    chunks: list[ReviewChunk] = Field(min_length=1)
    ingestion: ReviewIngestion

    @model_validator(mode="after")
    def validate_payload(self) -> Self:
        parts = self.repository_name.split("/")

        if len(parts) != 2 or not all(part.strip() for part in parts):
            raise ValueError("Invalid repository name")

        if len(self.chunks) != self.ingestion.chunk_count:
            raise ValueError("Inconsistent chunk count")

        file_indexes: dict[str, list[int]] = {}

        for chunk in self.chunks:
            file_indexes.setdefault(
                chunk.file_path,
                [],
            ).append(chunk.chunk_index)

        if len(file_indexes) != self.ingestion.accepted_files:
            raise ValueError("Inconsistent accepted file count")

        for indexes in file_indexes.values():
            if sorted(indexes) != list(range(len(indexes))):
                raise ValueError("Missing or duplicate chunk indexes")

        return self
