from __future__ import annotations

from typing import Any

import pytest

from app.agents.models import Finding
from app.ai.chunk_context import ChunkContext
from app.ai.finding_mapping import (
    FindingMappingError,
    map_chunk_finding,
    map_chunk_findings,
)


def make_context() -> ChunkContext:
    return ChunkContext(
        file_path="src/calculator.py",
        language="python",
        chunk_index=0,
        code="def divide(a, b):\n    return a / b",
        diff=(" 120: def divide(a, b):\n-121:     return 0\n+121:     return a / b"),
        line_map=(120, 121),
        added_lines=frozenset({121}),
    )


def make_finding(**overrides: Any) -> Finding:
    values: dict[str, Any] = {
        "agent_name": "bug",
        "category": "division-by-zero",
        "title": "Possible division by zero",
        "description": "The denominator may be zero.",
        "file_path": None,
        "line_number": 2,
        "severity": "high",
        "confidence": 90,
        "remediation": "Validate the denominator.",
        "evidence": {},
        "verified": False,
    }

    values.update(overrides)

    return Finding.model_validate(values)


def test_maps_valid_added_line() -> None:
    mapped = map_chunk_finding(
        make_finding(),
        make_context(),
    )

    assert mapped.file_path == "src/calculator.py"
    assert mapped.line_number == 121


def test_preserves_finding_details() -> None:
    original = make_finding()

    mapped = map_chunk_finding(
        original,
        make_context(),
    )

    assert mapped.agent_name == original.agent_name
    assert mapped.category == original.category
    assert mapped.title == original.title
    assert mapped.description == original.description
    assert mapped.severity == original.severity
    assert mapped.confidence == original.confidence
    assert mapped.remediation == original.remediation


def test_assigns_missing_file_path() -> None:
    mapped = map_chunk_finding(
        make_finding(file_path=None),
        make_context(),
    )

    assert mapped.file_path == "src/calculator.py"


def test_accepts_matching_file_path() -> None:
    mapped = map_chunk_finding(
        make_finding(file_path="src/calculator.py"),
        make_context(),
    )

    assert mapped.file_path == "src/calculator.py"


@pytest.mark.parametrize(
    "file_path",
    [
        "src/other.py",
        "../calculator.py",
        "/src/calculator.py",
        "",
    ],
)
def test_rejects_different_file_path(
    file_path: str,
) -> None:
    with pytest.raises(
        FindingMappingError,
        match="different file",
    ):
        map_chunk_finding(
            make_finding(file_path=file_path),
            make_context(),
        )


def test_records_mapping_evidence() -> None:
    mapped = map_chunk_finding(
        make_finding(),
        make_context(),
    )

    assert mapped.evidence["source"] == "github_pr_chunk"
    assert mapped.evidence["chunk_index"] == 0
    assert mapped.evidence["local_line"] == 2
    assert mapped.evidence["original_line"] == 121
    assert mapped.evidence["line_mapping_verified"] is True
    assert mapped.evidence["is_added_line"] is True


def test_preserves_existing_evidence() -> None:
    mapped = map_chunk_finding(
        make_finding(
            evidence={
                "explanation": "Unchecked denominator",
            }
        ),
        make_context(),
    )

    assert mapped.evidence["explanation"] == "Unchecked denominator"

    assert mapped.evidence["original_line"] == 121


def test_overwrites_untrusted_mapping_evidence() -> None:
    mapped = map_chunk_finding(
        make_finding(
            evidence={
                "source": "untrusted",
                "chunk_index": 999,
                "local_line": 999,
                "original_line": 999,
                "line_mapping_verified": False,
                "is_added_line": False,
            }
        ),
        make_context(),
    )

    assert mapped.evidence["source"] == "github_pr_chunk"
    assert mapped.evidence["chunk_index"] == 0
    assert mapped.evidence["local_line"] == 2
    assert mapped.evidence["original_line"] == 121
    assert mapped.evidence["line_mapping_verified"] is True
    assert mapped.evidence["is_added_line"] is True


def test_does_not_mutate_original_finding() -> None:
    original = make_finding(
        evidence={"original": True},
        verified=True,
    )

    mapped = map_chunk_finding(
        original,
        make_context(),
    )

    assert original.file_path is None
    assert original.line_number == 2
    assert original.evidence == {"original": True}
    assert original.verified is True

    assert mapped is not original
    assert mapped.line_number == 121


def test_resets_agent_verification_flag() -> None:
    mapped = map_chunk_finding(
        make_finding(verified=True),
        make_context(),
    )

    assert mapped.verified is False
    assert mapped.evidence["line_mapping_verified"] is True


@pytest.mark.parametrize(
    "line_number",
    [-10, -1, 0, 3, 100, 121],
)
def test_rejects_out_of_range_lines(
    line_number: int,
) -> None:
    with pytest.raises(
        FindingMappingError,
        match="outside the chunk",
    ):
        map_chunk_finding(
            make_finding(line_number=line_number),
            make_context(),
        )


@pytest.mark.parametrize(
    "line_number",
    [True, False, 1.5, "2", [], {}],
)
def test_rejects_invalid_line_number_types(
    line_number: Any,
) -> None:
    # Bypass Pydantic coercion to test defensive validation.
    finding = make_finding().model_copy(update={"line_number": line_number})

    with pytest.raises(
        FindingMappingError,
        match="must be an integer",
    ):
        map_chunk_finding(
            finding,
            make_context(),
        )


def test_rejects_unchanged_context_line() -> None:
    with pytest.raises(
        FindingMappingError,
        match="unchanged context line",
    ):
        map_chunk_finding(
            make_finding(line_number=1),
            make_context(),
        )


def test_optionally_accepts_context_line() -> None:
    mapped = map_chunk_finding(
        make_finding(line_number=1),
        make_context(),
        added_lines_only=False,
    )

    assert mapped.line_number == 120
    assert mapped.evidence["is_added_line"] is False
    assert mapped.evidence["line_mapping_verified"] is True


def test_accepts_file_level_finding() -> None:
    mapped = map_chunk_finding(
        make_finding(line_number=None),
        make_context(),
    )

    assert mapped.file_path == "src/calculator.py"
    assert mapped.line_number is None
    assert mapped.evidence["original_line"] is None
    assert mapped.evidence["local_line"] is None
    assert mapped.evidence["line_mapping_verified"] is False
    assert mapped.evidence["is_added_line"] is False


def test_resets_file_level_verification_flag() -> None:
    mapped = map_chunk_finding(
        make_finding(
            line_number=None,
            verified=True,
        ),
        make_context(),
    )

    assert mapped.verified is False


def test_rejects_disabled_file_level_finding() -> None:
    with pytest.raises(
        FindingMappingError,
        match="File-level findings are disabled",
    ):
        map_chunk_finding(
            make_finding(line_number=None),
            make_context(),
            allow_file_level=False,
        )


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("agent_name", "agent name is empty"),
        ("category", "category is empty"),
        ("title", "title is empty"),
        ("description", "description is empty"),
    ],
)
@pytest.mark.parametrize("value", ["", "   "])
def test_rejects_empty_required_fields(
    field: str,
    message: str,
    value: str,
) -> None:
    with pytest.raises(
        FindingMappingError,
        match=message,
    ):
        map_chunk_finding(
            make_finding(**{field: value}),
            make_context(),
        )


@pytest.mark.parametrize(
    ("field", "limit", "message"),
    [
        ("agent_name", 64, "agent name exceeds"),
        ("category", 64, "category exceeds"),
        ("title", 255, "title exceeds"),
    ],
)
def test_rejects_oversized_storage_fields(
    field: str,
    limit: int,
    message: str,
) -> None:
    with pytest.raises(
        FindingMappingError,
        match=message,
    ):
        map_chunk_finding(
            make_finding(**{field: "x" * (limit + 1)}),
            make_context(),
        )


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("agent_name", 64),
        ("category", 64),
        ("title", 255),
    ],
)
def test_accepts_storage_field_boundaries(
    field: str,
    limit: int,
) -> None:
    mapped = map_chunk_finding(
        make_finding(**{field: "x" * limit}),
        make_context(),
    )

    assert len(getattr(mapped, field)) == limit


def test_maps_non_contiguous_source_lines() -> None:
    context = ChunkContext(
        file_path="main.py",
        language="python",
        chunk_index=3,
        code="first = 1\nsecond = 2",
        diff="+10: first = 1\n+100: second = 2",
        line_map=(10, 100),
        added_lines=frozenset({10, 100}),
    )

    mapped = map_chunk_finding(
        make_finding(line_number=2),
        context,
    )

    assert mapped.file_path == "main.py"
    assert mapped.line_number == 100
    assert mapped.evidence["chunk_index"] == 3


def make_deleted_context() -> ChunkContext:
    return ChunkContext(
        file_path="deleted.py",
        language="python",
        chunk_index=0,
        code="",
        diff="-15: obsolete = True",
        line_map=(),
        added_lines=frozenset(),
    )


def test_rejects_line_finding_for_deleted_chunk() -> None:
    with pytest.raises(
        FindingMappingError,
        match="outside the chunk",
    ):
        map_chunk_finding(
            make_finding(line_number=1),
            make_deleted_context(),
        )


def test_accepts_file_level_finding_for_deleted_chunk() -> None:
    mapped = map_chunk_finding(
        make_finding(line_number=None),
        make_deleted_context(),
    )

    assert mapped.file_path == "deleted.py"
    assert mapped.line_number is None
    assert mapped.verified is False


def test_maps_multiple_valid_findings() -> None:
    result = map_chunk_findings(
        [
            make_finding(),
            make_finding(title="Another valid finding"),
        ],
        make_context(),
    )

    assert result.accepted_count == 2
    assert result.rejected_count == 0
    assert result.rejected == ()

    assert all(finding.line_number == 121 for finding in result.findings)


def test_separates_accepted_and_rejected_findings() -> None:
    result = map_chunk_findings(
        [
            make_finding(),
            make_finding(line_number=999),
            make_finding(line_number=1),
            make_finding(line_number=None),
            make_finding(file_path="other.py"),
        ],
        make_context(),
    )

    assert result.accepted_count == 2
    assert result.rejected_count == 3

    assert result.findings[0].line_number == 121
    assert result.findings[1].line_number is None

    reasons = [rejected.reason for rejected in result.rejected]

    assert "Finding line is outside the chunk" in reasons
    assert "Finding references an unchanged context line" in reasons
    assert "Finding references a different file" in reasons


def test_records_rejected_finding_identity() -> None:
    result = map_chunk_findings(
        [
            make_finding(
                agent_name="security",
                category="unsafe-input",
                line_number=999,
            )
        ],
        make_context(),
    )

    assert result.accepted_count == 0
    assert result.rejected_count == 1

    rejected = result.rejected[0]

    assert rejected.agent_name == "security"
    assert rejected.category == "unsafe-input"
    assert rejected.reason == "Finding line is outside the chunk"


def test_handles_empty_finding_list() -> None:
    result = map_chunk_findings(
        [],
        make_context(),
    )

    assert result.accepted_count == 0
    assert result.rejected_count == 0
    assert result.findings == ()
    assert result.rejected == ()


def test_batch_respects_context_line_policy() -> None:
    result = map_chunk_findings(
        [make_finding(line_number=1)],
        make_context(),
        added_lines_only=False,
    )

    assert result.accepted_count == 1
    assert result.rejected_count == 0
    assert result.findings[0].line_number == 120


def test_batch_respects_file_level_policy() -> None:
    result = map_chunk_findings(
        [make_finding(line_number=None)],
        make_context(),
        allow_file_level=False,
    )

    assert result.accepted_count == 0
    assert result.rejected_count == 1

    assert result.rejected[0].reason == "File-level findings are disabled"


def test_preserves_unicode_finding_content() -> None:
    mapped = map_chunk_finding(
        make_finding(
            title="入力検証",
            description="入力値を検証してください。",
        ),
        make_context(),
    )

    assert mapped.title == "入力検証"
    assert mapped.description == "入力値を検証してください。"
    assert mapped.line_number == 121
