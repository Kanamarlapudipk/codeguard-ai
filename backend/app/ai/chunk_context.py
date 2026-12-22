from __future__ import annotations

from dataclasses import dataclass

from app.agents.base import AgentContext
from app.ai.review_input import (
    ReviewChunk,
    StructuredPRReviewInput,
)


class ChunkContextError(ValueError):
    """Raised when a chunk cannot be mapped safely."""


@dataclass(frozen=True)
class ChunkContext:
    file_path: str
    language: str | None
    chunk_index: int
    code: str
    diff: str
    line_map: tuple[int, ...]
    added_lines: frozenset[int]

    @property
    def has_reviewable_code(self) -> bool:
        return bool(self.line_map)

    @property
    def has_added_lines(self) -> bool:
        return bool(self.added_lines)

    @property
    def start_line(self) -> int | None:
        return min(self.line_map) if self.line_map else None

    @property
    def end_line(self) -> int | None:
        return max(self.line_map) if self.line_map else None

    def resolve_line(
        self,
        local_line: int,
    ) -> int:
        if isinstance(local_line, bool):
            raise ChunkContextError("Invalid local line number")

        if local_line < 1 or local_line > len(self.line_map):
            raise ChunkContextError("Local line number is outside the chunk")

        return self.line_map[local_line - 1]

    def is_added_line(
        self,
        local_line: int,
    ) -> bool:
        return self.resolve_line(local_line) in self.added_lines

    def to_agent_context(self) -> AgentContext:
        if not self.has_reviewable_code:
            raise ChunkContextError("Chunk contains no current-file lines")

        return AgentContext(
            code=self.code,
            file_path=self.file_path,
            language=self.language,
        )


def build_chunk_context(
    chunk: ReviewChunk,
) -> ChunkContext:
    code_lines: list[str] = []
    diff_lines: list[str] = []
    line_map: list[int] = []
    added_lines: set[int] = set()

    previous_new_line: int | None = None

    for line in chunk.lines:
        if line.kind == "removed":
            diff_lines.append(f"-{line.old_line}: {line.content}")
            continue

        new_line = line.new_line

        if new_line is None:
            raise ChunkContextError("Current-file line is missing its line number")

        if previous_new_line is not None and new_line <= previous_new_line:
            raise ChunkContextError("Current-file line numbers must increase")

        previous_new_line = new_line

        code_lines.append(line.content)
        line_map.append(new_line)

        if line.kind == "added":
            added_lines.add(new_line)
            diff_lines.append(f"+{new_line}: {line.content}")
        else:
            diff_lines.append(f" {new_line}: {line.content}")

    return ChunkContext(
        file_path=chunk.file_path,
        language=chunk.language,
        chunk_index=chunk.chunk_index,
        code="\n".join(code_lines),
        diff="\n".join(diff_lines),
        line_map=tuple(line_map),
        added_lines=frozenset(added_lines),
    )


def build_chunk_contexts(
    payload: StructuredPRReviewInput,
) -> list[ChunkContext]:
    contexts: list[ChunkContext] = []
    last_lines: dict[str, int] = {}

    ordered_chunks = sorted(
        payload.chunks,
        key=lambda chunk: (
            chunk.file_path,
            chunk.chunk_index,
        ),
    )

    for chunk in ordered_chunks:
        context = build_chunk_context(chunk)

        previous_end = last_lines.get(context.file_path)

        if (
            previous_end is not None
            and context.start_line is not None
            and context.start_line <= previous_end
        ):
            raise ChunkContextError("Overlapping or unordered chunk line numbers")

        if context.end_line is not None:
            last_lines[context.file_path] = context.end_line

        contexts.append(context)

    return contexts
