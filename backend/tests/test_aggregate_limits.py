import pytest

from app.ai.limits import (
    ReviewSizeLimitError,
    validate_review_bytes,
    validate_review_size,
)
from app.services.ingestion import (
    ingest_github_files,
    ingest_github_files_with_report,
)


def make_file(
    path: str,
    size_bytes: int,
) -> dict[str, object]:
    header = "@@ -1,0 +1,1 @@\n+"
    patch = header + "x" * (size_bytes - len(header))

    return {
        "filename": path,
        "status": "modified",
        "patch": patch,
        "additions": 1,
        "deletions": 0,
    }


def test_byte_limit_below_maximum() -> None:
    assert validate_review_bytes(500, 1) == 500


def test_byte_limit_exact_maximum() -> None:
    assert validate_review_bytes(1024, 1) == 1024


def test_byte_limit_above_maximum() -> None:
    with pytest.raises(ReviewSizeLimitError):
        validate_review_bytes(1025, 1)


def test_byte_limit_rejects_negative_size() -> None:
    with pytest.raises(ValueError):
        validate_review_bytes(-1, 1)


@pytest.mark.parametrize("limit", [0, -1])
def test_byte_limit_rejects_invalid_configuration(
    limit: int,
) -> None:
    with pytest.raises(ValueError):
        validate_review_bytes(100, limit)


def test_existing_string_validation_preserved() -> None:
    assert validate_review_size("hello", 1) == 5


def test_aggregate_below_limit() -> None:
    report = ingest_github_files_with_report(
        [
            make_file("main.py", 400),
            make_file("utils.py", 400),
        ],
        max_size_kb=1,
    )

    assert report.total_patch_bytes == 800
    assert report.accepted_files == 2
    assert report.complete is True


def test_aggregate_exact_limit() -> None:
    report = ingest_github_files_with_report(
        [
            make_file("main.py", 512),
            make_file("utils.py", 512),
        ],
        max_size_kb=1,
    )

    assert report.total_patch_bytes == 1024
    assert report.accepted_files == 2


def test_aggregate_above_limit() -> None:
    with pytest.raises(ReviewSizeLimitError):
        ingest_github_files_with_report(
            [
                make_file("main.py", 600),
                make_file("utils.py", 600),
            ],
            max_size_kb=1,
        )


def test_aggregate_rejects_one_byte_over_limit() -> None:
    with pytest.raises(ReviewSizeLimitError):
        ingest_github_files_with_report(
            [
                make_file("main.py", 512),
                make_file("utils.py", 513),
            ],
            max_size_kb=1,
        )


def test_aggregate_excludes_skipped_files() -> None:
    report = ingest_github_files_with_report(
        [
            make_file("main.py", 600),
            make_file("package-lock.json", 600),
        ],
        max_size_kb=1,
    )

    assert report.total_patch_bytes == 600
    assert report.accepted_files == 1
    assert len(report.skipped_files) == 1


def test_aggregate_tracks_oversized_individual_file() -> None:
    report = ingest_github_files_with_report(
        [
            make_file("main.py", 500),
            make_file("large.py", 2000),
        ],
        max_size_kb=1,
    )

    assert report.total_patch_bytes == 500
    assert report.accepted_files == 1
    assert report.skipped_files[0].reason == "file_size_limit"
    assert report.complete is False


def test_aggregate_measures_unicode_bytes() -> None:
    patch = "@@ -1,0 +1,1 @@\n+" + "త" * 200

    files: list[dict[str, object]] = [
        {
            "filename": "first.py",
            "patch": patch,
        },
        {
            "filename": "second.py",
            "patch": patch,
        },
    ]

    with pytest.raises(ReviewSizeLimitError):
        ingest_github_files_with_report(
            files,
            max_size_kb=1,
        )


def test_legacy_wrapper_enforces_aggregate_limit() -> None:
    with pytest.raises(ReviewSizeLimitError):
        ingest_github_files(
            [
                make_file("main.py", 700),
                make_file("utils.py", 700),
            ],
            max_size_kb=1,
        )
