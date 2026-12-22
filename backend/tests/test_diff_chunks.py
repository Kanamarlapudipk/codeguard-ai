import json

import pytest

from app.ai.diff_chunks import (
    DiffChunkLimitError,
    chunk_changed_file,
    chunk_changed_files,
)
from app.services.ingestion import (
    ChangedFile,
    parse_unified_diff,
)


def make_file(
    path: str = "main.py",
    patch: str = ("@@ -10,1 +10,3 @@\n existing()\n+first()\n+second()\n"),
) -> ChangedFile:
    return ChangedFile(
        path=path,
        status="modified",
        language="python",
        lines=parse_unified_diff(patch, path),
    )


def test_chunk_preserves_file_path() -> None:
    chunks = chunk_changed_file(make_file())

    assert len(chunks) == 1
    assert chunks[0].file_path == "main.py"
    assert chunks[0].language == "python"


def test_chunk_preserves_original_line_numbers() -> None:
    chunk = chunk_changed_file(make_file())[0]

    assert chunk.start_line == 10
    assert chunk.end_line == 12


def test_chunk_respects_line_limit() -> None:
    chunks = chunk_changed_file(
        make_file(),
        max_lines=2,
    )

    assert len(chunks) == 2
    assert len(chunks[0].lines) == 2
    assert len(chunks[1].lines) == 1


def test_chunk_indexes_are_sequential() -> None:
    chunks = chunk_changed_file(
        make_file(),
        max_lines=1,
    )

    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]


def test_chunk_preserves_all_lines() -> None:
    changed_file = make_file()

    chunks = chunk_changed_file(
        changed_file,
        max_lines=1,
    )

    reconstructed = tuple(line for chunk in chunks for line in chunk.lines)

    assert reconstructed == changed_file.lines


def test_chunk_respects_token_limit() -> None:
    chunks = chunk_changed_file(
        make_file(),
        max_tokens=350,
    )

    assert len(chunks) > 1

    assert all(chunk.estimated_tokens <= 350 for chunk in chunks)


def test_chunk_rejects_oversized_line() -> None:
    patch = "@@ -1,0 +1,1 @@\n+" + "x" * 2000

    with pytest.raises(DiffChunkLimitError):
        chunk_changed_file(
            make_file(patch=patch),
            max_tokens=500,
        )


def test_chunk_empty_file() -> None:
    assert chunk_changed_file(make_file(patch="")) == []


def test_chunk_removed_line_mapping() -> None:
    changed_file = make_file(patch="@@ -5,1 +4,0 @@\n-removed()")

    chunk = chunk_changed_file(changed_file)[0]

    assert chunk.start_line is None
    assert chunk.end_line is None
    assert chunk.lines[0].old_line == 5
    assert chunk.lines[0].kind == "removed"


def test_chunk_render_returns_structured_json() -> None:
    chunk = chunk_changed_file(make_file())[0]

    payload = json.loads(chunk.render())

    assert payload["file_path"] == "main.py"
    assert payload["chunk_index"] == 0
    assert payload["lines"][1]["kind"] == "added"
    assert payload["lines"][1]["new_line"] == 11


def test_multiple_files_remain_separate() -> None:
    chunks = chunk_changed_files(
        [
            make_file("auth.py"),
            make_file("utils.py"),
        ]
    )

    assert len(chunks) == 2

    assert [chunk.file_path for chunk in chunks] == ["auth.py", "utils.py"]


def test_chunk_preserves_unicode() -> None:
    changed_file = make_file(patch='@@ -1,0 +1,1 @@\n+message = "తెలుగు"')

    chunk = chunk_changed_file(changed_file)[0]

    assert "తెలుగు" in chunk.render()


@pytest.mark.parametrize("limit", [0, -1])
def test_invalid_token_limit(limit: int) -> None:
    with pytest.raises(ValueError):
        chunk_changed_file(
            make_file(),
            max_tokens=limit,
        )


@pytest.mark.parametrize("limit", [0, -1])
def test_invalid_line_limit(limit: int) -> None:
    with pytest.raises(ValueError):
        chunk_changed_file(
            make_file(),
            max_lines=limit,
        )


def test_empty_file_collection() -> None:
    assert chunk_changed_files([]) == []


def test_invalid_collection_limits() -> None:
    with pytest.raises(ValueError):
        chunk_changed_files([], max_tokens=0)
