from __future__ import annotations

import ast
import difflib
from dataclasses import dataclass


@dataclass(frozen=True)
class FixProposal:
    file_path: str
    before: str
    after: str
    patch: str
    explanation: str
    confidence: int


def validate_syntax(language: str | None, content: str) -> tuple[bool, str | None]:
    if language != "python":
        return True, None
    try:
        ast.parse(content)
        return True, None
    except SyntaxError as exc:
        return False, f"line {exc.lineno}: {exc.msg}"


def generate_simple_fix(
    file_path: str,
    before: str,
    after: str,
    explanation: str,
    language: str | None = None,
) -> FixProposal | None:
    valid, error = validate_syntax(language, after)
    if not valid:
        return None
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
        )
    )
    return FixProposal(file_path, before, after, diff, explanation, 70)
