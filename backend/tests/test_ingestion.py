from app.services.ingestion import parse_unified_diff


def test_diff_added_line() -> None:
    patch = "@@ -1,0 +1,1 @@\n+print('hello')"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 1
    assert lines[0].kind == "added"
    assert lines[0].old_line is None
    assert lines[0].new_line == 1
    assert lines[0].content == "print('hello')"


def test_diff_removed_line() -> None:
    patch = "@@ -5,1 +4,0 @@\n-old_function()"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 1
    assert lines[0].kind == "removed"
    assert lines[0].old_line == 5
    assert lines[0].new_line is None


def test_diff_context_line() -> None:
    patch = "@@ -10,1 +20,1 @@\n unchanged()"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 1
    assert lines[0].kind == "context"
    assert lines[0].old_line == 10
    assert lines[0].new_line == 20


def test_diff_ignores_file_headers() -> None:
    patch = "--- a/main.py\n+++ b/main.py\n@@ -1,1 +1,1 @@\n-old()\n+new()\n"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 2
    assert lines[0].content == "old()"
    assert lines[1].content == "new()"


def test_diff_preserves_increment_operator() -> None:
    patch = "@@ -1,0 +1,1 @@\n+++counter;"

    lines = parse_unified_diff(patch, "main.js")

    assert len(lines) == 1
    assert lines[0].kind == "added"
    assert lines[0].content == "++counter;"


def test_diff_preserves_decrement_operator() -> None:
    patch = "@@ -1,1 +0,0 @@\n---counter;"

    lines = parse_unified_diff(patch, "main.js")

    assert len(lines) == 1
    assert lines[0].kind == "removed"
    assert lines[0].content == "--counter;"


def test_diff_multiple_hunks() -> None:
    patch = "@@ -10,1 +10,1 @@\n-old_a()\n+new_a()\n@@ -50,1 +50,1 @@\n-old_b()\n+new_b()\n"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 4
    assert lines[0].old_line == 10
    assert lines[1].new_line == 10
    assert lines[2].old_line == 50
    assert lines[3].new_line == 50


def test_diff_ignores_no_newline_marker() -> None:
    patch = "@@ -1,1 +1,1 @@\n-old()\n+new()\n\\ No newline at end of file\n"

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 2


def test_diff_empty_patch() -> None:
    assert parse_unified_diff("", "main.py") == ()


def test_diff_without_valid_hunk() -> None:
    patch = "+unexpected()\n-unknown()"

    assert parse_unified_diff(patch, "main.py") == ()


def test_diff_preserves_unicode_content() -> None:
    patch = '@@ -1,0 +1,1 @@\n+message = "తెలుగు"'

    lines = parse_unified_diff(patch, "main.py")

    assert len(lines) == 1
    assert lines[0].content == 'message = "తెలుగు"'
