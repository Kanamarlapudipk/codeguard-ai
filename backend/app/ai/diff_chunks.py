from __future__ import annotations

import json
from dataclasses import dataclass

from app.ai.limits import estimate_prompt_tokens
from app.services.ingestion import ChangedFile, DiffLine


class DiffChunkLimitError(ValueError):
    """Raised when a diff line cannot fit inside a chunk."""


@dataclass(frozen=True)
class DiffChunk:
    file_path: str
    language: str | None
    chunk_index: int
    lines: tuple[DiffLine, ...]

    @property
    def start_line(self) -> int | None:
        numbers = [line.new_line for line in self.lines if line.new_line is not None]
        return min(numbers) if numbers else None

    @property
    def end_line(self) -> int | None:
        numbers = [line.new_line for line in self.lines if line.new_line is not None]
        return max(numbers) if numbers else None

    def render(self) -> str:
        return json.dumps(
            {
                "file_path": self.file_path,
                "language": self.language,
                "chunk_index": self.chunk_index,
                "lines": [
                    {
                        "kind": line.kind,
                        "old_line": line.old_line,
                        "new_line": line.new_line,
                        "content": line.content,
                    }
                    for line in self.lines
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @property
    def estimated_tokens(self) -> int:
        return estimate_prompt_tokens(self.render())


def chunk_changed_file(
    changed_file: ChangedFile,
    max_tokens: int = 1500,
    max_lines: int = 40,
) -> list[DiffChunk]:
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    if max_lines <= 0:
        raise ValueError("max_lines must be positive")

    chunks: list[DiffChunk] = []
    current: list[DiffLine] = []

    def make_chunk(
        lines: list[DiffLine],
    ) -> DiffChunk:
        return DiffChunk(
            file_path=changed_file.path,
            language=changed_file.language,
            chunk_index=len(chunks),
            lines=tuple(lines),
        )

    for line in changed_file.lines:
        candidate = make_chunk([*current, line])

        if len(candidate.lines) > max_lines or candidate.estimated_tokens > max_tokens:
            if current:
                chunks.append(make_chunk(current))
                current = []

            candidate = make_chunk([line])

            if candidate.estimated_tokens > max_tokens:
                raise DiffChunkLimitError(f"Diff line exceeds chunk budget: {changed_file.path}")

        current.append(line)

    if current:
        chunks.append(make_chunk(current))

    return chunks


def chunk_changed_files(
    files: list[ChangedFile],
    max_tokens: int = 1500,
    max_lines: int = 40,
) -> list[DiffChunk]:
    if max_tokens <= 0 or max_lines <= 0:
        raise ValueError("Chunk limits must be positive")

    chunks: list[DiffChunk] = []

    for changed_file in files:
        chunks.extend(
            chunk_changed_file(
                changed_file,
                max_tokens=max_tokens,
                max_lines=max_lines,
            )
        )

    return chunks
