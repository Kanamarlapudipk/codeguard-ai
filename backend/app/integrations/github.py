from __future__ import annotations

from typing import Any, cast

import httpx
from fastapi import HTTPException


class GitHubClient:
    def __init__(self, token: str, timeout: float = 10.0) -> None:
        self.token = token
        self.timeout = timeout
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-Github-Api-Version": "2022-11-28",
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        async with httpx.AsyncClient(
            base_url="https://api.github.com",
            headers=self.headers,
            timeout=self.timeout,
        ) as client:
            response = await client.request(method, path, **kwargs)
            if response.status_code == 401:
                raise HTTPException(status_code=401, detail="GitHub authentication required")
            if response.status_code == 403:
                raise HTTPException(status_code=403, detail="GitHub API permission denied")
            if response.status_code >= 400:
                raise HTTPException(status_code=response.status_code, detail="GitHub API error")
            return cast(Any, response.json())

    async def get_user(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self._request("GET", "/user"))

    async def list_repositories(self, page: int = 1, per_page: int = 30) -> list[dict[str, Any]]:
        return cast(
            list[dict[str, Any]],
            await self._request("GET", "/user/repos", params={"page": page, "per_page": per_page}),
        )

    async def get_repository(self, owner: str, repo: str) -> dict[str, Any]:
        return cast(dict[str, Any], await self._request("GET", f"/repos/{owner}/{repo}"))

    async def list_branches(self, owner: str, repo: str, page: int = 1) -> list[dict[str, Any]]:
        return cast(
            list[dict[str, Any]],
            await self._request(
                "GET", f"/repos/{owner}/{repo}/branches", params={"page": page, "per_page": 100}
            ),
        )

    async def list_pull_requests(
        self, owner: str, repo: str, state: str = "open", page: int = 1
    ) -> list[dict[str, Any]]:
        return cast(
            list[dict[str, Any]],
            await self._request(
                "GET",
                f"/repos/{owner}/{repo}/pulls",
                params={"state": state, "page": page, "per_page": 100},
            ),
        )

    async def get_pull_request(self, owner: str, repo: str, number: int) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._request("GET", f"/repos/{owner}/{repo}/pulls/{number}")
        )

    async def get_changed_files(self, owner: str, repo: str, number: int) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = await self._request(
                "GET",
                f"/repos/{owner}/{repo}/pulls/{number}/files",
                params={"page": page, "per_page": 100},
            )
            if not batch:
                break
            files.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return files

    async def create_review(
        self, owner: str, repo: str, number: int, body: str, comments: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._request(
                "POST",
                f"/repos/{owner}/{repo}/pulls/{number}/reviews",
                json={"body": body, "event": "COMMENT", "comments": comments},
            ),
        )


async def exchange_oauth_code(code: str, client_id: str, client_secret: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={"client_id": client_id, "client_secret": client_secret, "code": code},
        )
        response.raise_for_status()
        payload = response.json()
    token = payload.get("access_token")
    if not token:
        raise HTTPException(status_code=400, detail="GitHub OAuth code was rejected")
    return str(token)
