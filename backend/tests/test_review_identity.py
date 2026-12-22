from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.services.review_identity import (
    build_manual_review_key,
    build_pr_review_key,
)

AUTHOR_ID = uuid.uuid4()
REPOSITORY_ID = uuid.uuid4()
PR_ID = uuid.uuid4()


def manual_key(**kwargs: Any) -> str:
    options = {
        "author_id": AUTHOR_ID,
        "repository_id": REPOSITORY_ID,
        "code": "print('hello')",
        "file_path": "main.py",
        **kwargs,
    }

    return build_manual_review_key(**options)


def pr_key(**kwargs: Any) -> str:
    options = {
        "author_id": AUTHOR_ID,
        "repository_id": REPOSITORY_ID,
        "pull_request_id": PR_ID,
        "head_sha": "abc123",
        "base_sha": "def456",
        **kwargs,
    }

    return build_pr_review_key(**options)


def test_manual_key_is_deterministic() -> None:
    assert manual_key() == manual_key()


def test_pr_key_is_deterministic() -> None:
    assert pr_key() == pr_key()


def test_manual_code_changes_key() -> None:
    assert manual_key() != manual_key(code="print('updated')")


def test_manual_file_path_changes_key() -> None:
    assert manual_key() != manual_key(file_path="utils.py")


def test_manual_author_changes_key() -> None:
    assert manual_key() != manual_key(author_id=uuid.uuid4())


def test_manual_repository_changes_key() -> None:
    assert manual_key() != manual_key(repository_id=uuid.uuid4())


def test_manual_pr_changes_key() -> None:
    assert manual_key() != manual_key(pull_request_id=PR_ID)


def test_manual_client_key_changes_key() -> None:
    assert manual_key(client_key="request-one") != manual_key(client_key="request-two")


def test_client_key_cannot_override_code_identity() -> None:
    assert manual_key(client_key="same-request") != manual_key(
        client_key="same-request",
        code="different code",
    )


def test_pr_head_changes_key() -> None:
    assert pr_key() != pr_key(head_sha="new-head")


def test_pr_base_changes_key() -> None:
    assert pr_key() != pr_key(base_sha="new-base")


def test_pr_author_changes_key() -> None:
    assert pr_key() != pr_key(author_id=uuid.uuid4())


def test_pr_repository_changes_key() -> None:
    assert pr_key() != pr_key(repository_id=uuid.uuid4())


def test_pr_identifier_changes_key() -> None:
    assert pr_key() != pr_key(pull_request_id=uuid.uuid4())


def test_pr_sha_normalization() -> None:
    assert pr_key() == pr_key(
        head_sha=" ABC123 ",
        base_sha=" DEF456 ",
    )


def test_review_modes_have_distinct_keys() -> None:
    assert manual_key() != pr_key()


def test_keys_fit_database_column() -> None:
    assert len(manual_key()) <= 255
    assert len(pr_key()) <= 255


def test_long_client_key_has_fixed_output_length() -> None:
    assert len(manual_key(client_key="x" * 10000)) == len(manual_key())


def test_unicode_code_is_supported() -> None:
    assert manual_key(code="print('తెలుగు')") == manual_key(code="print('తెలుగు')")


def test_raw_code_is_not_exposed_in_key() -> None:
    code = "private-example-code"

    assert code not in manual_key(code=code)


@pytest.mark.parametrize("code", ["", "   ", "\n"])
def test_rejects_empty_manual_code(code: str) -> None:
    with pytest.raises(ValueError):
        manual_key(code=code)


@pytest.mark.parametrize(
    "field",
    ["head_sha", "base_sha"],
)
def test_rejects_empty_sha(field: str) -> None:
    with pytest.raises(ValueError):
        pr_key(**{field: ""})
