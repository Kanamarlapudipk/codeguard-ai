from __future__ import annotations

import hashlib
import json
import uuid


def _digest(value: object) -> str:
    serialized = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def build_manual_review_key(
    author_id: uuid.UUID,
    repository_id: uuid.UUID,
    code: str,
    file_path: str | None = None,
    pull_request_id: uuid.UUID | None = None,
    client_key: str | None = None,
) -> str:
    if not code.strip():
        raise ValueError("Manual review requires non-empty code")

    identity = {
        "version": 1,
        "input_type": "manual",
        "author_id": str(author_id),
        "repository_id": str(repository_id),
        "pull_request_id": (str(pull_request_id) if pull_request_id is not None else None),
        "code_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
        "file_path": file_path,
        "client_key": client_key,
    }

    return f"review:v1:manual:{_digest(identity)}"


def build_pr_review_key(
    author_id: uuid.UUID,
    repository_id: uuid.UUID,
    pull_request_id: uuid.UUID,
    head_sha: str,
    base_sha: str,
) -> str:
    if not head_sha.strip() or not base_sha.strip():
        raise ValueError("Pull request commit SHAs are required")

    identity = {
        "version": 1,
        "input_type": "github_pr",
        "author_id": str(author_id),
        "repository_id": str(repository_id),
        "pull_request_id": str(pull_request_id),
        "head_sha": head_sha.strip().lower(),
        "base_sha": base_sha.strip().lower(),
    }

    return f"review:v1:github_pr:{_digest(identity)}"
