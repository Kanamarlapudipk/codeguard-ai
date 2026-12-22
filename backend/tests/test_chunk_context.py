from __future__ import annotations

import pytest

from app.ai.chunk_context import (
    ChunkContextError,
    build_chunk_context,
    build_chunk_contexts,
)
from app.ai.review_input import (
    ReviewChunk,
    ReviewDiffLine,
    ReviewIngestion,
    StructuredPRReviewInput,
)


def make_chunk(
    file_path: str = "src/calculator.py",
    chunk_index: int = 0,
    start_line: int = 120,
) -> ReviewChunk:
    return ReviewChunk(
        file_path=file_path,
        language="python",
        chunk_index=chunk_index,
        lines=[
            ReviewDiffLine(
                kind="context",
                old_line=start_line,
                new_line=start_line,
                content="def divide(a, b):",
            ),
            ReviewDiffLine(
                kind="removed",
                old_line=start_line + 1,
                new_line=None,
                content="    return 0",
            ),
            ReviewDiffLine(
                kind="added",
                old_line=None,
                new_line=start_line + 1,
                content="    return a / b",
            ),
        ],
    )


def make_payload(
    chunks: list[ReviewChunk],
) -> StructuredPRReviewInput:
    file_count = len({chunk.file_path for chunk in chunks})

    return StructuredPRReviewInput(
        input_type="github_pr",
        repository_name="owner/repository",
        pull_number=2,
        head_sha="a" * 40,
        base_sha="b" * 40,
        chunks=chunks,
        ingestion=ReviewIngestion(
            total_files=file_count,
            accepted_files=file_count,
            truncated_files=0,
            total_patch_bytes=4096,
            complete=True,
            skipped_files=[],
            chunk_count=len(chunks),
        ),
    )


def test_preserves_chunk_metadata() -> None:
    context = build_chunk_context(make_chunk(chunk_index=3))

    assert context.file_path == "src/calculator.py"
    assert context.language == "python"
    assert context.chunk_index == 3


def test_builds_current_file_code() -> None:
    context = build_chunk_context(make_chunk())

    assert context.code == ("def divide(a, b):\n    return a / b")


def test_excludes_removed_lines_from_code() -> None:
    context = build_chunk_context(make_chunk())

    assert "return 0" not in context.code
    assert "return 0" in context.diff


def test_preserves_complete_diff_representation() -> None:
    context = build_chunk_context(make_chunk())

    assert context.diff == (" 120: def divide(a, b):\n-121:     return 0\n+121:     return a / b")


def test_preserves_original_line_map() -> None:
    context = build_chunk_context(make_chunk())

    assert context.line_map == (120, 121)
    assert context.resolve_line(1) == 120
    assert context.resolve_line(2) == 121


def test_preserves_added_line_numbers() -> None:
    context = build_chunk_context(make_chunk())

    assert context.added_lines == frozenset({121})
    assert context.is_added_line(1) is False
    assert context.is_added_line(2) is True


def test_reports_reviewable_code() -> None:
    context = build_chunk_context(make_chunk())

    assert context.has_reviewable_code is True
    assert context.has_added_lines is True


def test_reports_original_line_range() -> None:
    context = build_chunk_context(make_chunk())

    assert context.start_line == 120
    assert context.end_line == 121


@pytest.mark.parametrize(
    "local_line",
    [-10, -1, 0, 3, 100],
)
def test_rejects_out_of_range_local_lines(
    local_line: int,
) -> None:
    context = build_chunk_context(make_chunk())

    with pytest.raises(
        ChunkContextError,
        match="outside the chunk",
    ):
        context.resolve_line(local_line)


@pytest.mark.parametrize("local_line", [True, False])
def test_rejects_boolean_line_numbers(
    local_line: bool,
) -> None:
    context = build_chunk_context(make_chunk())

    with pytest.raises(
        ChunkContextError,
        match="Invalid local line number",
    ):
        context.resolve_line(local_line)


def test_converts_to_agent_context() -> None:
    context = build_chunk_context(make_chunk())

    agent_context = context.to_agent_context()

    assert agent_context.code == context.code
    assert agent_context.file_path == context.file_path
    assert agent_context.language == context.language


def test_preserves_blank_lines() -> None:
    chunk = ReviewChunk(
        file_path="main.py",
        language="python",
        chunk_index=0,
        lines=[
            ReviewDiffLine(
                kind="added",
                new_line=10,
                content="first = 1",
            ),
            ReviewDiffLine(
                kind="added",
                new_line=11,
                content="",
            ),
            ReviewDiffLine(
                kind="added",
                new_line=12,
                content="second = 2",
            ),
        ],
    )

    context = build_chunk_context(chunk)

    assert context.code == "first = 1\n\nsecond = 2"
    assert context.line_map == (10, 11, 12)
    assert context.resolve_line(3) == 12


def test_preserves_non_contiguous_line_numbers() -> None:
    chunk = ReviewChunk(
        file_path="main.py",
        chunk_index=0,
        lines=[
            ReviewDiffLine(
                kind="added",
                new_line=10,
                content="first = 1",
            ),
            ReviewDiffLine(
                kind="added",
                new_line=100,
                content="second = 2",
            ),
        ],
    )

    context = build_chunk_context(chunk)

    assert context.line_map == (10, 100)
    assert context.resolve_line(2) == 100
    assert context.start_line == 10
    assert context.end_line == 100


def test_handles_context_only_chunk() -> None:
    chunk = ReviewChunk(
        file_path="main.py",
        chunk_index=0,
        lines=[
            ReviewDiffLine(
                kind="context",
                old_line=10,
                new_line=10,
                content="value = 1",
            )
        ],
    )

    context = build_chunk_context(chunk)

    assert context.has_reviewable_code is True
    assert context.has_added_lines is False
    assert context.added_lines == frozenset()
    assert context.is_added_line(1) is False


def make_deletion_only_chunk() -> ReviewChunk:
    return ReviewChunk(
        file_path="deleted.py",
        language="python",
        chunk_index=0,
        lines=[
            ReviewDiffLine(
                kind="removed",
                old_line=15,
                content="obsolete = True",
            )
        ],
    )


def test_preserves_deletion_only_chunk() -> None:
    context = build_chunk_context(make_deletion_only_chunk())

    assert context.code == ""
    assert context.diff == "-15: obsolete = True"
    assert context.line_map == ()
    assert context.has_reviewable_code is False
    assert context.has_added_lines is False
    assert context.start_line is None
    assert context.end_line is None


def test_rejects_deletion_only_agent_context() -> None:
    context = build_chunk_context(make_deletion_only_chunk())

    with pytest.raises(
        ChunkContextError,
        match="no current-file lines",
    ):
        context.to_agent_context()


def test_rejects_line_resolution_for_deleted_chunk() -> None:
    context = build_chunk_context(make_deletion_only_chunk())

    with pytest.raises(ChunkContextError):
        context.resolve_line(1)


def test_rejects_missing_current_line_number() -> None:
    chunk = make_chunk()

    # Simulate invalid data introduced after schema validation.
    chunk.lines[0].new_line = None

    with pytest.raises(
        ChunkContextError,
        match="missing its line number",
    ):
        build_chunk_context(chunk)


@pytest.mark.parametrize(
    "new_line",
    [119, 120],
)
def test_rejects_non_increasing_line_numbers(
    new_line: int,
) -> None:
    chunk = make_chunk()
    chunk.lines[2].new_line = new_line

    with pytest.raises(
        ChunkContextError,
        match="must increase",
    ):
        build_chunk_context(chunk)


def test_orders_chunks_by_index() -> None:
    payload = make_payload(
        [
            make_chunk(
                chunk_index=1,
                start_line=200,
            ),
            make_chunk(
                chunk_index=0,
                start_line=100,
            ),
        ]
    )

    contexts = build_chunk_contexts(payload)

    assert [item.chunk_index for item in contexts] == [0, 1]
    assert [item.start_line for item in contexts] == [100, 200]


def test_orders_chunks_by_file_path() -> None:
    payload = make_payload(
        [
            make_chunk(file_path="z.py"),
            make_chunk(file_path="a.py"),
            make_chunk(file_path="m.py"),
        ]
    )

    contexts = build_chunk_contexts(payload)

    assert [item.file_path for item in contexts] == [
        "a.py",
        "m.py",
        "z.py",
    ]


def test_accepts_same_line_numbers_in_different_files() -> None:
    payload = make_payload(
        [
            make_chunk(file_path="a.py"),
            make_chunk(file_path="b.py"),
        ]
    )

    contexts = build_chunk_contexts(payload)

    assert len(contexts) == 2
    assert contexts[0].line_map == contexts[1].line_map


def test_rejects_overlapping_chunks() -> None:
    payload = make_payload(
        [
            make_chunk(
                chunk_index=0,
                start_line=100,
            ),
            make_chunk(
                chunk_index=1,
                start_line=101,
            ),
        ]
    )

    with pytest.raises(
        ChunkContextError,
        match="Overlapping or unordered",
    ):
        build_chunk_contexts(payload)


def test_rejects_reversed_chunk_line_ranges() -> None:
    payload = make_payload(
        [
            make_chunk(
                chunk_index=0,
                start_line=200,
            ),
            make_chunk(
                chunk_index=1,
                start_line=100,
            ),
        ]
    )

    with pytest.raises(
        ChunkContextError,
        match="Overlapping or unordered",
    ):
        build_chunk_contexts(payload)


def test_preserves_deletion_only_chunks_in_payload() -> None:
    payload = make_payload(
        [
            make_deletion_only_chunk(),
            make_chunk(file_path="main.py"),
        ]
    )

    contexts = build_chunk_contexts(payload)

    assert len(contexts) == 2
    assert contexts[0].file_path == "deleted.py"
    assert contexts[0].has_reviewable_code is False
    assert contexts[1].has_reviewable_code is True


def test_accepts_adjacent_non_overlapping_chunks() -> None:
    payload = make_payload(
        [
            make_chunk(
                chunk_index=0,
                start_line=100,
            ),
            make_chunk(
                chunk_index=1,
                start_line=102,
            ),
        ]
    )

    contexts = build_chunk_contexts(payload)

    assert len(contexts) == 2
    assert contexts[0].end_line == 101
    assert contexts[1].start_line == 102


def test_preserves_unicode_content() -> None:
    chunk = ReviewChunk(
        file_path="main.py",
        chunk_index=0,
        lines=[
            ReviewDiffLine(
                kind="added",
                new_line=5,
                content="message = 'こんにちは'",
            )
        ],
    )

    context = build_chunk_context(chunk)

    assert context.code == "message = 'こんにちは'"
    assert context.resolve_line(1) == 5
