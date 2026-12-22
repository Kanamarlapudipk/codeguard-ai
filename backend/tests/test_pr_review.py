from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.services.pr_review import prepare_pr_review


def make_file(
    path: str = "src/main.py",
    content: str = "print('hello')",
) -> dict[str, Any]:
    return {
        "filename": path,
        "status": "modified",
        "patch": f"@@ -1,0 +1,1 @@\n+{content}",
        "additions": 1,
        "deletions": 0,
    }


def make_pr(
    state: str = "open",
    head_sha: str = "head-sha",
    base_sha: str = "base-sha",
    changed_files: int = 1,
) -> dict[str, Any]:
    return {
        "number": 7,
        "state": state,
        "head": {"sha": head_sha},
        "base": {"sha": base_sha},
        "changed_files": changed_files,
    }


def make_github() -> AsyncMock:
    github = AsyncMock()

    github.get_user.return_value = {
        "login": "personal-owner",
    }

    github.get_repository.return_value = {
        "id": 123,
        "full_name": "personal-owner/demo",
        "owner": {
            "login": "personal-owner",
            "type": "User",
        },
    }

    github.get_pull_request.return_value = make_pr()
    github.get_changed_files.return_value = [
        make_file(),
    ]

    return github


def prepare(
    github: AsyncMock,
    **kwargs: Any,
) -> Any:
    options = {
        "repository_name": "personal-owner/demo",
        "repository_github_id": 123,
        "pull_number": 7,
        **kwargs,
    }

    return asyncio.run(prepare_pr_review(github, **options))


def test_prepare_personal_pr() -> None:
    github = make_github()
    result = prepare(github)

    assert result.repository_name == "personal-owner/demo"
    assert result.pull_number == 7
    assert result.head_sha == "head-sha"
    assert result.base_sha == "base-sha"
    assert result.report.complete is True
    assert len(result.chunks) == 1

    github.get_changed_files.assert_awaited_once_with(
        "personal-owner",
        "demo",
        7,
    )

    assert github.get_pull_request.await_count == 2


def test_payload_is_json_serializable() -> None:
    result = prepare(make_github())
    payload = result.to_payload()

    assert json.loads(json.dumps(payload)) == payload
    assert payload["input_type"] == "github_pr"
    assert payload["ingestion"]["complete"] is True
    assert payload["ingestion"]["chunk_count"] == 1


def test_payload_preserves_original_line_numbers() -> None:
    github = make_github()

    github.get_changed_files.return_value = [
        {
            "filename": "src/main.py",
            "status": "modified",
            "patch": ("@@ -10,2 +10,2 @@\n keep()\n-old()\n+new()"),
            "additions": 1,
            "deletions": 1,
        }
    ]

    payload = prepare(github).to_payload()
    chunk = payload["chunks"][0]

    assert chunk["file_path"] == "src/main.py"
    assert chunk["language"] == "python"

    assert [
        (
            line["kind"],
            line["old_line"],
            line["new_line"],
        )
        for line in chunk["lines"]
    ] == [
        ("context", 10, 10),
        ("removed", 11, None),
        ("added", None, 11),
    ]


@pytest.mark.parametrize(
    "repository_name",
    ["", "demo", "owner/repo/extra", "/demo"],
)
def test_invalid_repository_name(
    repository_name: str,
) -> None:
    github = make_github()

    with pytest.raises(HTTPException) as exc:
        prepare(
            github,
            repository_name=repository_name,
        )

    assert exc.value.status_code == 422
    github.get_user.assert_not_awaited()


@pytest.mark.parametrize("number", [0, -1])
def test_invalid_pr_number(number: int) -> None:
    github = make_github()

    with pytest.raises(HTTPException) as exc:
        prepare(github, pull_number=number)

    assert exc.value.status_code == 422
    github.get_user.assert_not_awaited()


def test_rejects_non_personal_owner() -> None:
    github = make_github()

    with pytest.raises(HTTPException) as exc:
        prepare(
            github,
            repository_name="other-owner/demo",
        )

    assert exc.value.status_code == 403
    github.get_repository.assert_not_awaited()
    github.get_changed_files.assert_not_awaited()


def test_rejects_organization_repository() -> None:
    github = make_github()

    github.get_repository.return_value["owner"]["type"] = "Organization"

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 403
    github.get_changed_files.assert_not_awaited()


def test_rejects_repository_id_mismatch() -> None:
    github = make_github()

    with pytest.raises(HTTPException) as exc:
        prepare(
            github,
            repository_github_id=999,
        )

    assert exc.value.status_code == 403
    github.get_changed_files.assert_not_awaited()


def test_rejects_repository_owner_mismatch() -> None:
    github = make_github()

    github.get_repository.return_value["owner"]["login"] = "different-owner"

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 403
    github.get_changed_files.assert_not_awaited()


def test_rejects_closed_pr() -> None:
    github = make_github()
    github.get_pull_request.return_value = make_pr(
        state="closed",
    )

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 409
    github.get_changed_files.assert_not_awaited()


@pytest.mark.parametrize(
    "field",
    ["head", "base"],
)
def test_rejects_missing_sha(field: str) -> None:
    github = make_github()
    metadata = make_pr()
    metadata[field] = {}

    github.get_pull_request.return_value = metadata

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 502
    github.get_changed_files.assert_not_awaited()


def test_rejects_incomplete_changed_files() -> None:
    github = make_github()

    github.get_pull_request.return_value = make_pr(
        changed_files=2,
    )

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "field",
    ["head_sha", "base_sha"],
)
def test_rejects_changed_pr_snapshot(
    field: str,
) -> None:
    github = make_github()

    github.get_pull_request.side_effect = [
        make_pr(),
        make_pr(**{field: "updated-sha"}),
    ]

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 409


def test_rejects_pr_closed_during_preparation() -> None:
    github = make_github()

    github.get_pull_request.side_effect = [
        make_pr(),
        make_pr(state="closed"),
    ]

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 409


def test_rejects_aggregate_size_limit() -> None:
    github = make_github()

    github.get_pull_request.return_value = make_pr(
        changed_files=2,
    )

    github.get_changed_files.return_value = [
        make_file("first.py", "x" * 600),
        make_file("second.py", "y" * 600),
    ]

    with pytest.raises(HTTPException) as exc:
        prepare(github, max_size_kb=1)

    assert exc.value.status_code == 413


def test_rejects_no_reviewable_files() -> None:
    github = make_github()

    github.get_changed_files.return_value = [
        make_file("package-lock.json"),
    ]

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 422


def test_rejects_oversized_diff_line() -> None:
    github = make_github()

    github.get_changed_files.return_value = [
        make_file(content="x" * 2000),
    ]

    with pytest.raises(HTTPException) as exc:
        prepare(github)

    assert exc.value.status_code == 422


def test_payload_reports_skipped_files() -> None:
    github = make_github()

    github.get_pull_request.return_value = make_pr(
        changed_files=2,
    )

    github.get_changed_files.return_value = [
        make_file(),
        make_file("package-lock.json"),
    ]

    payload = prepare(github).to_payload()
    report = payload["ingestion"]

    assert report["total_files"] == 2
    assert report["accepted_files"] == 1
    assert report["complete"] is False

    assert report["skipped_files"] == [
        {
            "path": "package-lock.json",
            "reason": "excluded_file",
        }
    ]


def test_payload_reports_truncated_files() -> None:
    github = make_github()

    file = make_file()
    file["additions"] = 10

    github.get_changed_files.return_value = [file]

    payload = prepare(github).to_payload()

    assert payload["ingestion"]["truncated_files"] == 1
    assert payload["ingestion"]["complete"] is False


def test_preparation_does_not_publish_review() -> None:
    github = make_github()

    prepare(github)

    github.create_review.assert_not_awaited()
