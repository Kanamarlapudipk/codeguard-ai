from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import HTTPException

from app.integrations.github import GitHubClient, exchange_oauth_code

OWNER = "synthetic-owner"
REPOSITORY = "synthetic-repository"
TOKEN = "synthetic-test-token"  # noqa: S105 - synthetic test credential
PULL_NUMBER = 7

REPOSITORY_PATH = f"/repos/{OWNER}/{REPOSITORY}"
PULL_PATH = f"{REPOSITORY_PATH}/pulls/{PULL_NUMBER}"

RequestHandler = Callable[[httpx.Request], httpx.Response]
TransportInstaller = Callable[[RequestHandler], None]


@pytest.fixture
def mock_github_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> TransportInstaller:
    original_client = httpx.AsyncClient

    def install(handler: RequestHandler) -> None:
        def create_client(
            *args: Any,
            **kwargs: Any,
        ) -> httpx.AsyncClient:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", create_client)

    return install


def assert_github_headers(request: httpx.Request) -> None:
    assert request.url.scheme == "https"
    assert request.url.host == "api.github.com"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.headers["X-Github-Api-Version"] == "2022-11-28"


def test_get_authenticated_user(
    mock_github_transport: TransportInstaller,
) -> None:
    expected = {
        "id": 123,
        "login": OWNER,
        "type": "User",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == "/user"
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(GitHubClient(TOKEN).get_user())

    assert result == expected


@pytest.mark.parametrize(
    ("page", "per_page"),
    [(1, 30), (3, 100)],
)
def test_list_repositories(
    mock_github_transport: TransportInstaller,
    page: int,
    per_page: int,
) -> None:
    expected = [
        {
            "id": 10,
            "full_name": f"{OWNER}/{REPOSITORY}",
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == "/user/repos"
        assert dict(request.url.params) == {
            "page": str(page),
            "per_page": str(per_page),
        }
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).list_repositories(
            page=page,
            per_page=per_page,
        )
    )

    assert result == expected


def test_get_repository(
    mock_github_transport: TransportInstaller,
) -> None:
    expected = {
        "id": 10,
        "full_name": f"{OWNER}/{REPOSITORY}",
        "private": False,
        "default_branch": "main",
        "owner": {
            "login": OWNER,
            "type": "User",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == REPOSITORY_PATH
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(GitHubClient(TOKEN).get_repository(OWNER, REPOSITORY))

    assert result == expected


def test_list_branches(
    mock_github_transport: TransportInstaller,
) -> None:
    expected = [
        {"name": "main"},
        {"name": "feature/calculator"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == f"{REPOSITORY_PATH}/branches"
        assert dict(request.url.params) == {
            "page": "2",
            "per_page": "100",
        }
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).list_branches(
            OWNER,
            REPOSITORY,
            page=2,
        )
    )

    assert result == expected


@pytest.mark.parametrize("state", ["open", "closed", "all"])
def test_list_pull_requests(
    mock_github_transport: TransportInstaller,
    state: str,
) -> None:
    expected = [
        {
            "number": PULL_NUMBER,
            "title": "Synthetic calculator changes",
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == f"{REPOSITORY_PATH}/pulls"
        assert dict(request.url.params) == {
            "state": state,
            "page": "2",
            "per_page": "100",
        }
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).list_pull_requests(
            OWNER,
            REPOSITORY,
            state=state,
            page=2,
        )
    )

    assert result == expected


def test_get_pull_request(
    mock_github_transport: TransportInstaller,
) -> None:
    expected = {
        "number": PULL_NUMBER,
        "state": "open",
        "head": {"sha": "a" * 40},
        "base": {"sha": "b" * 40},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == PULL_PATH
        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).get_pull_request(
            OWNER,
            REPOSITORY,
            PULL_NUMBER,
        )
    )

    assert result == expected


@pytest.mark.parametrize(
    ("status_code", "expected_detail"),
    [
        (401, "GitHub authentication required"),
        (403, "GitHub API permission denied"),
        (404, "GitHub API error"),
        (422, "GitHub API error"),
        (429, "GitHub API error"),
        (500, "GitHub API error"),
        (503, "GitHub API error"),
    ],
)
def test_github_http_error_mapping(
    mock_github_transport: TransportInstaller,
    status_code: int,
    expected_detail: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        return httpx.Response(
            status_code,
            json={"message": "Synthetic upstream error"},
        )

    mock_github_transport(handler)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(GitHubClient(TOKEN).get_user())

    assert exc.value.status_code == status_code
    assert exc.value.detail == expected_detail


@pytest.mark.parametrize(
    ("file_count", "expected_pages"),
    [
        (0, [1]),
        (1, [1]),
        (99, [1]),
        (100, [1, 2]),
        (101, [1, 2]),
        (200, [1, 2, 3]),
        (205, [1, 2, 3]),
    ],
)
def test_changed_files_pagination(
    mock_github_transport: TransportInstaller,
    file_count: int,
    expected_pages: list[int],
) -> None:
    expected_files = [
        {
            "filename": f"src/file_{index}.py",
            "status": "modified",
            "patch": "@@ -1 +1 @@\n-old\n+new",
        }
        for index in range(file_count)
    ]

    requested_pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == f"{PULL_PATH}/files"
        assert request.url.params["per_page"] == "100"

        page = int(request.url.params["page"])
        requested_pages.append(page)

        start = (page - 1) * 100
        end = start + 100

        return httpx.Response(
            200,
            json=expected_files[start:end],
        )

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).get_changed_files(
            OWNER,
            REPOSITORY,
            PULL_NUMBER,
        )
    )

    assert result == expected_files
    assert requested_pages == expected_pages


def test_changed_files_second_page_failure(
    mock_github_transport: TransportInstaller,
) -> None:
    requested_pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "GET"
        assert request.url.path == f"{PULL_PATH}/files"

        page = int(request.url.params["page"])
        requested_pages.append(page)

        if page == 1:
            return httpx.Response(
                200,
                json=[{"filename": f"file_{index}.py"} for index in range(100)],
            )

        return httpx.Response(
            503,
            json={"message": "Unavailable"},
        )

    mock_github_transport(handler)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            GitHubClient(TOKEN).get_changed_files(
                OWNER,
                REPOSITORY,
                PULL_NUMBER,
            )
        )

    assert exc.value.status_code == 503
    assert requested_pages == [1, 2]


@pytest.mark.parametrize(
    "comments",
    [
        [],
        [
            {
                "path": "src/calculator.py",
                "line": 42,
                "body": "Synthetic review finding",
            }
        ],
    ],
)
def test_create_review_request_payload(
    mock_github_transport: TransportInstaller,
    comments: list[dict[str, Any]],
) -> None:
    expected = {
        "id": 500,
        "state": "COMMENTED",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "POST"
        assert request.url.path == f"{PULL_PATH}/reviews"

        assert json.loads(request.content) == {
            "body": "Synthetic review summary",
            "event": "COMMENT",
            "comments": comments,
        }

        return httpx.Response(200, json=expected)

    mock_github_transport(handler)

    result = asyncio.run(
        GitHubClient(TOKEN).create_review(
            OWNER,
            REPOSITORY,
            PULL_NUMBER,
            body="Synthetic review summary",
            comments=comments,
        )
    )

    assert result == expected


def test_create_review_permission_denied(
    mock_github_transport: TransportInstaller,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert_github_headers(request)
        assert request.method == "POST"
        assert request.url.path == f"{PULL_PATH}/reviews"

        return httpx.Response(
            403,
            json={"message": "Permission denied"},
        )

    mock_github_transport(handler)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            GitHubClient(TOKEN).create_review(
                OWNER,
                REPOSITORY,
                PULL_NUMBER,
                body="Synthetic review",
                comments=[],
            )
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == "GitHub API permission denied"


def test_oauth_code_exchange_success(
    mock_github_transport: TransportInstaller,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == ("https://github.com/login/oauth/access_token")
        assert request.headers["Accept"] == "application/json"

        assert parse_qs(request.content.decode()) == {
            "client_id": ["synthetic-client-id"],
            "client_secret": ["synthetic-client-secret"],
            "code": ["synthetic-oauth-code"],
        }

        return httpx.Response(
            200,
            json={
                "access_token": TOKEN,
                "token_type": "bearer",
            },
        )

    mock_github_transport(handler)

    result = asyncio.run(
        exchange_oauth_code(
            "synthetic-oauth-code",
            "synthetic-client-id",
            "synthetic-client-secret",
        )
    )

    assert result == TOKEN


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"error": "bad_verification_code"},
        {"access_token": ""},
        {"access_token": None},
    ],
)
def test_oauth_code_exchange_rejected(
    mock_github_transport: TransportInstaller,
    payload: dict[str, Any],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        return httpx.Response(200, json=payload)

    mock_github_transport(handler)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            exchange_oauth_code(
                "synthetic-invalid-code",
                "synthetic-client-id",
                "synthetic-client-secret",
            )
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "GitHub OAuth code was rejected"


@pytest.mark.parametrize("status_code", [400, 401, 403, 500, 503])
def test_oauth_code_exchange_http_failure(
    mock_github_transport: TransportInstaller,
    status_code: int,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"

        return httpx.Response(
            status_code,
            json={"error": "synthetic_error"},
        )

    mock_github_transport(handler)

    with pytest.raises(httpx.HTTPStatusError) as exc:
        asyncio.run(
            exchange_oauth_code(
                "synthetic-oauth-code",
                "synthetic-client-id",
                "synthetic-client-secret",
            )
        )

    assert exc.value.response.status_code == status_code


def test_github_network_timeout(
    mock_github_transport: TransportInstaller,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(
            "Synthetic timeout",
            request=request,
        )

    mock_github_transport(handler)

    with pytest.raises(httpx.ReadTimeout):
        asyncio.run(GitHubClient(TOKEN).get_user())


def test_github_invalid_json_response(
    mock_github_transport: TransportInstaller,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"invalid-json",
            headers={"Content-Type": "application/json"},
        )

    mock_github_transport(handler)

    with pytest.raises(ValueError):
        asyncio.run(GitHubClient(TOKEN).get_user())
