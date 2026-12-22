import pytest

from app.services.ingestion import (
    ingest_github_files,
    ingest_github_files_with_report,
)


def make_file(
    path: str = "main.py",
    patch: str = "@@ -1,0 +1,1 @@\n+print('hello')",
) -> dict[str, object]:
    return {
        "filename": path,
        "status": "modified",
        "patch": patch,
        "additions": 1,
        "deletions": 0,
    }


def test_report_accepts_valid_file() -> None:
    report = ingest_github_files_with_report([make_file()])

    assert report.total_files == 1
    assert report.accepted_files == 1
    assert report.complete is True


def test_report_tracks_missing_filename() -> None:
    report = ingest_github_files_with_report([{"patch": "+hello"}])

    assert report.accepted_files == 0
    assert report.skipped_files[0].reason == "missing_filename"


def test_report_tracks_excluded_file() -> None:
    report = ingest_github_files_with_report([make_file("node_modules/example.js")])

    assert report.skipped_files[0].reason == "excluded_file"
    assert report.complete is False


def test_report_tracks_missing_patch() -> None:
    report = ingest_github_files_with_report([{"filename": "image.png"}])

    assert report.skipped_files[0].reason == "missing_patch"


def test_report_tracks_empty_patch() -> None:
    report = ingest_github_files_with_report([make_file(patch="")])

    assert report.skipped_files[0].reason == "missing_patch"


def test_report_tracks_invalid_diff() -> None:
    report = ingest_github_files_with_report([make_file(patch="invalid patch")])

    assert report.skipped_files[0].reason == "invalid_or_empty_diff"


def test_report_tracks_oversized_file() -> None:
    patch = "@@ -1,0 +1,1 @@\n+" + "x" * 2000

    report = ingest_github_files_with_report(
        [make_file(patch=patch)],
        max_size_kb=1,
    )

    assert report.skipped_files[0].reason == "file_size_limit"


def test_report_detects_truncated_marker() -> None:
    report = ingest_github_files_with_report(
        [make_file(patch=("@@ -1,0 +1,1 @@\n+hello()\n[truncated]"))]
    )

    assert report.truncated_files == 1
    assert report.complete is False


def test_report_detects_missing_additions() -> None:
    file = make_file()
    file["additions"] = 10

    report = ingest_github_files_with_report([file])

    assert report.truncated_files == 1
    assert report.complete is False


def test_report_detects_missing_deletions() -> None:
    file = make_file()
    file["deletions"] = 5

    report = ingest_github_files_with_report([file])

    assert report.truncated_files == 1
    assert report.complete is False


def test_report_measures_actual_utf8_bytes() -> None:
    patch = '@@ -1,0 +1,1 @@\n+message = "తెలుగు"'

    report = ingest_github_files_with_report([make_file(patch=patch)])

    assert report.total_patch_bytes == len(patch.encode("utf-8"))


def test_report_tracks_multiple_files() -> None:
    report = ingest_github_files_with_report(
        [
            make_file("main.py"),
            make_file("utils.py"),
            make_file("package-lock.json"),
            {"filename": "image.png"},
        ]
    )

    assert report.total_files == 4
    assert report.accepted_files == 2
    assert len(report.skipped_files) == 2
    assert report.complete is False


def test_report_empty_collection() -> None:
    report = ingest_github_files_with_report([])

    assert report.total_files == 0
    assert report.accepted_files == 0
    assert report.total_patch_bytes == 0
    assert report.complete is False


@pytest.mark.parametrize("limit", [0, -1])
def test_report_rejects_invalid_size_limit(
    limit: int,
) -> None:
    with pytest.raises(ValueError):
        ingest_github_files_with_report(
            [],
            max_size_kb=limit,
        )


def test_legacy_ingestion_remains_compatible() -> None:
    files = [
        make_file("main.py"),
        make_file("package-lock.json"),
    ]

    result = ingest_github_files(files)

    assert len(result) == 1
    assert result[0].path == "main.py"
