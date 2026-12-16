from dataclasses import dataclass
from pathlib import Path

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


def parse_unified_diff(patch: str, path: str) -> tuple[DiffLine, ...]:
    old_line = new_line = 0
    parsed: list[DiffLine] = []
    for raw in patch.splitlines():
        if raw.startswith("@@"):
            import re

            match = re.search(r"-(\d+)(?:,\d+)? \+(\d+)(?:,\d+)?", raw)
            if match:
                old_line, new_line = int(match.group(1)), int(match.group(2))
        elif raw.startswith("+") and not raw.startswith("+++"):
            parsed.append(DiffLine(None, new_line, "added", raw[1:]))
            new_line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            parsed.append(DiffLine(old_line, None, "removed", raw[1:]))
            old_line += 1
        elif raw.startswith(" "):
            parsed.append(DiffLine(old_line, new_line, "context", raw[1:]))
            old_line += 1
            new_line += 1
    return tuple(parsed)


def ingest_github_files(
    files: list[dict[str, object]], max_size_kb: int = 512
) -> list[ChangedFile]:
    changed: list[ChangedFile] = []
    for item in files:
        path = str(item.get("filename", ""))
        if not path or is_excluded_file(path):
            continue
        if item.get("patch") is None:
            continue
        changes = item.get("changes", 0)
        change_count = int(changes) if isinstance(changes, (int, str)) else 0
        if change_count * 80 > max_size_kb * 1024:
            continue
        patch = str(item["patch"])
        changed.append(
            ChangedFile(
                path=path,
                status=str(item.get("status", "modified")),
                language=detect_language(path),
                lines=parse_unified_diff(patch, path),
                truncated="[truncated]" in patch.lower(),
            )
        )
    return changed
