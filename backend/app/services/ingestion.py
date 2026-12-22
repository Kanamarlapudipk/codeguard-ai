from dataclasses import dataclass
from pathlib import Path

from app.ai.limits import validate_review_bytes

GENERATED_MARKERS = ("generated", "vendor/", "node_modules/")
BINARY_STATUSES = {"removed"}


@dataclass(frozen=True)
class DiffLine:
    old_line: int | None
    new_line: int | None
    kind: str
    content: str


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: str
    language: str | None
    lines: tuple[DiffLine, ...]
    truncated: bool = False


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class IngestionReport:
    files: tuple[ChangedFile, ...]
    skipped_files: tuple[SkippedFile, ...]
    total_files: int
    total_patch_bytes: int

    @property
    def accepted_files(self) -> int:
        return len(self.files)

    @property
    def truncated_files(self) -> int:
        return sum(1 for file in self.files if file.truncated)

    @property
    def complete(self) -> bool:
        return (
            self.total_files > 0
            and self.accepted_files == self.total_files
            and not self.skipped_files
            and self.truncated_files == 0
        )


def detect_language(path: str) -> str | None:
    suffix = Path(path).suffix.lower()
    return {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".java": "java",
        ".go": "go",
        ".rs": "rust",
        ".c": "c",
        ".h": "c",
        ".cpp": "cpp",
        ".cs": "csharp",
        ".rb": "ruby",
        ".php": "php",
        ".md": "markdown",
        ".json": "json",
        ".yaml": "yaml",
        ".yml": "yaml",
    }.get(suffix)


def is_excluded_file(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    if any(marker in normalized for marker in ("vendor/", "node_modules/", "/dist/", "/build/")):
        return True
    name = Path(normalized).name
    return name.endswith((".min.js", ".lock")) or name in {"package-lock.json", "pnpm-lock.yaml"}


def parse_unified_diff(
    patch: str,
    path: str,
) -> tuple[DiffLine, ...]:
    import re

    old_line = new_line = 0
    inside_hunk = False
    parsed: list[DiffLine] = []

    for raw in patch.splitlines():
        if raw.startswith("@@"):
            match = re.match(
                r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@",
                raw,
            )

            inside_hunk = match is not None

            if match:
                old_line = int(match.group(1))
                new_line = int(match.group(2))

            continue

        if not inside_hunk:
            continue

        if raw.startswith("+"):
            parsed.append(
                DiffLine(
                    None,
                    new_line,
                    "added",
                    raw[1:],
                )
            )
            new_line += 1

        elif raw.startswith("-"):
            parsed.append(
                DiffLine(
                    old_line,
                    None,
                    "removed",
                    raw[1:],
                )
            )
            old_line += 1

        elif raw.startswith(" "):
            parsed.append(
                DiffLine(
                    old_line,
                    new_line,
                    "context",
                    raw[1:],
                )
            )
            old_line += 1
            new_line += 1

    return tuple(parsed)


def ingest_github_files_with_report(
    files: list[dict[str, object]],
    max_size_kb: int = 512,
) -> IngestionReport:
    if max_size_kb <= 0:
        raise ValueError("max_size_kb must be positive")

    changed: list[ChangedFile] = []
    skipped: list[SkippedFile] = []
    total_patch_bytes = 0
    max_bytes = max_size_kb * 1024

    for item in files:
        raw_path = item.get("filename")
        path = raw_path if isinstance(raw_path, str) else ""

        if not path.strip():
            skipped.append(SkippedFile("<unknown>", "missing_filename"))
            continue

        if is_excluded_file(path):
            skipped.append(SkippedFile(path, "excluded_file"))
            continue

        patch = item.get("patch")

        if not isinstance(patch, str) or not patch.strip():
            skipped.append(SkippedFile(path, "missing_patch"))
            continue

        patch_bytes = len(patch.encode("utf-8"))

        if patch_bytes > max_bytes:
            skipped.append(SkippedFile(path, "file_size_limit"))
            continue

        lines = parse_unified_diff(patch, path)

        if not lines:
            skipped.append(SkippedFile(path, "invalid_or_empty_diff"))
            continue
        validate_review_bytes(
            total_patch_bytes + patch_bytes,
            max_size_kb,
        )

        truncated = "[truncated]" in patch.lower()

        additions = item.get("additions")
        deletions = item.get("deletions")

        actual_additions = sum(1 for line in lines if line.kind == "added")

        actual_deletions = sum(1 for line in lines if line.kind == "removed")

        if isinstance(additions, int):
            if additions != actual_additions:
                truncated = True

        if isinstance(deletions, int):
            if deletions != actual_deletions:
                truncated = True

        changed.append(
            ChangedFile(
                path=path,
                status=str(item.get("status", "modified")),
                language=detect_language(path),
                lines=lines,
                truncated=truncated,
            )
        )

        total_patch_bytes += patch_bytes

    return IngestionReport(
        files=tuple(changed),
        skipped_files=tuple(skipped),
        total_files=len(files),
        total_patch_bytes=total_patch_bytes,
    )


def ingest_github_files(
    files: list[dict[str, object]],
    max_size_kb: int = 512,
) -> list[ChangedFile]:
    report = ingest_github_files_with_report(
        files,
        max_size_kb=max_size_kb,
    )

    return list(report.files)
