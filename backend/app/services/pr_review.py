from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from fastapi import HTTPException

from app.ai.diff_chunks import (
    DiffChunk,
    DiffChunkLimitError,
    chunk_changed_files,
)
from app.ai.limits import ReviewSizeLimitError
from app.integrations.github import GitHubClient
from app.services.ingestion import (
    IngestionReport,
    ingest_github_files_with_report,
)


@dataclass(frozen=True)
class PreparedPRReview:
    repository_name: str
    pull_number: int
    head_sha: str
    base_sha: str
    report: IngestionReport
    chunks: tuple[DiffChunk, ...]

    def to_payload(self) -> dict[str, Any]:
        return {
            "input_type": "github_pr",
            "repository_name": self.repository_name,
            "pull_number": self.pull_number,
            "head_sha": self.head_sha,
            "base_sha": self.base_sha,
            "chunks": [json.loads(chunk.render()) for chunk in self.chunks],
            "ingestion": {
                "total_files": self.report.total_files,
                "accepted_files": self.report.accepted_files,
                "truncated_files": self.report.truncated_files,
                "total_patch_bytes": self.report.total_patch_bytes,
                "complete": self.report.complete,
                "skipped_files": [asdict(file) for file in self.report.skipped_files],
                "chunk_count": len(self.chunks),
            },
        }


async def prepare_pr_review(
    github: GitHubClient,
    repository_name: str,
    repository_github_id: int,
    pull_number: int,
    max_size_kb: int = 512,
    max_chunk_tokens: int = 1500,
    max_chunk_lines: int = 40,
) -> PreparedPRReview:
    parts = repository_name.split("/")

    if len(parts) != 2 or not all(parts):
        raise HTTPException(
            status_code=422,
            detail="Invalid repository name",
        )

    owner, repo = parts

    if pull_number <= 0:
        raise HTTPException(
            status_code=422,
            detail="Invalid pull request number",
        )

    profile = await github.get_user()

    if owner.lower() != str(profile.get("login", "")).lower():
        raise HTTPException(
            status_code=403,
            detail="Organization repositories are not allowed",
        )

    repository = await github.get_repository(owner, repo)
    repository_owner = repository.get("owner") or {}

    if (
        str(repository_owner.get("login", "")).lower() != owner.lower()
        or str(repository_owner.get("type", "")).lower() != "user"
        or repository.get("id") != repository_github_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Personal repository ownership could not be verified",
        )

    pull_request = await github.get_pull_request(
        owner,
        repo,
        pull_number,
    )

    if pull_request.get("state") != "open":
        raise HTTPException(
            status_code=409,
            detail="Only open pull requests can be reviewed",
        )

    head_sha = str((pull_request.get("head") or {}).get("sha") or "")
    base_sha = str((pull_request.get("base") or {}).get("sha") or "")

    if not head_sha or not base_sha:
        raise HTTPException(
            status_code=502,
            detail="GitHub returned incomplete pull request metadata",
        )

    files = await github.get_changed_files(
        owner,
        repo,
        pull_number,
    )

    expected_files = pull_request.get("changed_files")

    if not isinstance(expected_files, int) or expected_files != len(files):
        raise HTTPException(
            status_code=422,
            detail="GitHub returned incomplete changed-file data",
        )

    latest = await github.get_pull_request(
        owner,
        repo,
        pull_number,
    )

    if (
        (latest.get("head") or {}).get("sha") != head_sha
        or (latest.get("base") or {}).get("sha") != base_sha
        or latest.get("state") != "open"
    ):
        raise HTTPException(
            status_code=409,
            detail="Pull request changed during preparation. Retry.",
        )

    try:
        report = ingest_github_files_with_report(
            files,
            max_size_kb=max_size_kb,
        )

        if not report.files:
            raise HTTPException(
                status_code=422,
                detail="No reviewable files found",
            )

        chunks = chunk_changed_files(
            list(report.files),
            max_tokens=max_chunk_tokens,
            max_lines=max_chunk_lines,
        )

    except ReviewSizeLimitError as exc:
        raise HTTPException(
            status_code=413,
            detail=str(exc),
        ) from exc

    except DiffChunkLimitError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return PreparedPRReview(
        repository_name=repository_name,
        pull_number=pull_number,
        head_sha=head_sha,
        base_sha=base_sha,
        report=report,
        chunks=tuple(chunks),
    )
