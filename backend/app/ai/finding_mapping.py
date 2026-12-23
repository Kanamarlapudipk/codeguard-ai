from __future__ import annotations

from dataclasses import dataclass

from app.agents.models import Finding
from app.ai.chunk_context import (
    ChunkContext,
    ChunkContextError,
)


class FindingMappingError(ValueError):
    """Raised when a finding cannot be mapped safely."""


@dataclass(frozen=True)
class RejectedFinding:
    agent_name: str
    category: str
    reason: str


@dataclass(frozen=True)
class FindingMappingResult:
    findings: tuple[Finding, ...]
    rejected: tuple[RejectedFinding, ...]

    @property
    def accepted_count(self) -> int:
        return len(self.findings)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected)


def map_chunk_finding(
    finding: Finding,
    context: ChunkContext,
    *,
    added_lines_only: bool = True,
    allow_file_level: bool = True,
) -> Finding:
    if finding.file_path is not None and finding.file_path != context.file_path:
        raise FindingMappingError("Finding references a different file")

    if not finding.agent_name.strip():
        raise FindingMappingError("Finding agent name is empty")

    if not finding.category.strip():
        raise FindingMappingError("Finding category is empty")

    if not finding.title.strip():
        raise FindingMappingError("Finding title is empty")

    if not finding.description.strip():
        raise FindingMappingError("Finding description is empty")

    if len(finding.agent_name) > 64:
        raise FindingMappingError("Finding agent name exceeds storage limit")

    if len(finding.category) > 64:
        raise FindingMappingError("Finding category exceeds storage limit")

    if len(finding.title) > 255:
        raise FindingMappingError("Finding title exceeds storage limit")

    local_line = finding.line_number

    evidence = dict(finding.evidence)

    evidence.update(
        {
            "source": "github_pr_chunk",
            "chunk_index": context.chunk_index,
            "local_line": local_line,
            "original_line": None,
            "line_mapping_verified": False,
            "is_added_line": False,
        }
    )

    if local_line is None:
        if not allow_file_level:
            raise FindingMappingError("File-level findings are disabled")

        return finding.model_copy(
            update={
                "file_path": context.file_path,
                "line_number": None,
                "evidence": evidence,
                "verified": False,
            }
        )

    if isinstance(local_line, bool) or not isinstance(local_line, int):
        raise FindingMappingError("Finding line number must be an integer")

    try:
        original_line = context.resolve_line(local_line)

        is_added = context.is_added_line(local_line)

    except ChunkContextError as exc:
        raise FindingMappingError("Finding line is outside the chunk") from exc

    if added_lines_only and not is_added:
        raise FindingMappingError("Finding references an unchanged context line")

    evidence.update(
        {
            "original_line": original_line,
            "line_mapping_verified": True,
            "is_added_line": is_added,
        }
    )

    return finding.model_copy(
        update={
            "file_path": context.file_path,
            "line_number": original_line,
            "evidence": evidence,
            "verified": False,
        }
    )


def map_chunk_findings(
    findings: list[Finding],
    context: ChunkContext,
    *,
    added_lines_only: bool = True,
    allow_file_level: bool = True,
) -> FindingMappingResult:
    accepted: list[Finding] = []
    rejected: list[RejectedFinding] = []

    for finding in findings:
        try:
            mapped = map_chunk_finding(
                finding,
                context,
                added_lines_only=added_lines_only,
                allow_file_level=allow_file_level,
            )

        except FindingMappingError as exc:
            rejected.append(
                RejectedFinding(
                    agent_name=finding.agent_name,
                    category=finding.category,
                    reason=str(exc),
                )
            )
            continue

        accepted.append(mapped)

    return FindingMappingResult(
        findings=tuple(accepted),
        rejected=tuple(rejected),
    )
