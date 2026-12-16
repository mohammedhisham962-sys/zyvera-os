"""GitHub integration adapter with explicit credential boundary and dev mock support."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


class GitHubIntegrationError(RuntimeError):
    """Raised when a GitHub API request fails or credentials are missing."""


@dataclass(frozen=True)
class GitHubRepoMetadata:
    full_name: str
    default_branch: str
    private: bool
    html_url: str
    is_mock: bool = False


@dataclass(frozen=True)
class GitHubPullRequestResult:
    number: int
    html_url: str
    state: str
    head_branch: str
    base_branch: str
    is_mock: bool = False


class GitHubAdapter:
    """Real GitHub REST v3 adapter requiring least-privilege organization credentials."""

    def __init__(self, *, owner: str, repo: str, token: str | None) -> None:
        self.owner = owner.strip()
        self.repo = repo.strip()
        self._token = token.strip() if token else None
        self.api_base = "https://api.github.com"

    @property
    def has_credentials(self) -> bool:
        return bool(self._token)

    def _headers(self) -> dict[str, str]:
        if not self._token:
            raise GitHubIntegrationError(
                "GitHub credentials are not configured for this project. "
                "Add a least-privilege token or switch repository auth_mode to 'mock'."
            )
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def verify_repository(self) -> GitHubRepoMetadata:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(
                f"{self.api_base}/repos/{self.owner}/{self.repo}",
                headers=self._headers(),
            )
        if res.status_code in {401, 403}:
            raise GitHubIntegrationError("GitHub credentials rejected or lack repository scope.")
        if res.status_code == 404:
            raise GitHubIntegrationError(f"GitHub repository '{self.owner}/{self.repo}' not found.")
        if res.status_code >= 400:
            raise GitHubIntegrationError(f"GitHub API error ({res.status_code}).")
        data = res.json()
        return GitHubRepoMetadata(
            full_name=str(data["full_name"]),
            default_branch=str(data.get("default_branch", "main")),
            private=bool(data.get("private", True)),
            html_url=str(data["html_url"]),
            is_mock=False,
        )

    async def list_branches(self) -> list[str]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(
                f"{self.api_base}/repos/{self.owner}/{self.repo}/branches",
                headers=self._headers(),
            )
        if res.status_code >= 400:
            raise GitHubIntegrationError(f"Failed to list GitHub branches ({res.status_code}).")
        return [str(item["name"]) for item in res.json()]

    async def create_pull_request(
        self,
        *,
        title: str,
        body: str,
        head_branch: str,
        base_branch: str,
    ) -> GitHubPullRequestResult:
        async with httpx.AsyncClient(timeout=12.0) as client:
            res = await client.post(
                f"{self.api_base}/repos/{self.owner}/{self.repo}/pulls",
                headers=self._headers(),
                json={
                    "title": title[:250],
                    "body": body,
                    "head": head_branch,
                    "base": base_branch,
                },
            )
        if res.status_code >= 400:
            raise GitHubIntegrationError(f"Failed to open GitHub pull request ({res.status_code}).")
        data = res.json()
        return GitHubPullRequestResult(
            number=int(data["number"]),
            html_url=str(data["html_url"]),
            state=str(data.get("state", "open")),
            head_branch=head_branch,
            base_branch=base_branch,
            is_mock=False,
        )

    async def get_pull_request(self, pr_number: int) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            pr_res = await client.get(
                f"{self.api_base}/repos/{self.owner}/{self.repo}/pulls/{pr_number}",
                headers=self._headers(),
            )
            if pr_res.status_code >= 400:
                raise GitHubIntegrationError(f"Failed to fetch PR #{pr_number} ({pr_res.status_code}).")
            reviews_res = await client.get(
                f"{self.api_base}/repos/{self.owner}/{self.repo}/pulls/{pr_number}/reviews",
                headers=self._headers(),
            )
        pr_data = pr_res.json()
        reviews = reviews_res.json() if reviews_res.status_code == 200 else []
        return {
            "number": pr_data.get("number"),
            "state": pr_data.get("state"),
            "merged": bool(pr_data.get("merged", False)),
            "html_url": pr_data.get("html_url"),
            "review_count": len(reviews) if isinstance(reviews, list) else 0,
            "is_mock": False,
        }


class MockGitHubAdapter:
    """Explicit development/test GitHub adapter (never makes remote network calls)."""

    def __init__(self, *, owner: str, repo: str, default_branch: str = "main") -> None:
        self.owner = owner.strip() or "zyvera-client"
        self.repo = repo.strip() or "project-repo"
        self.default_branch = default_branch

    async def verify_repository(self) -> GitHubRepoMetadata:
        return GitHubRepoMetadata(
            full_name=f"{self.owner}/{self.repo}",
            default_branch=self.default_branch,
            private=True,
            html_url=f"https://github.com/{self.owner}/{self.repo}",
            is_mock=True,
        )

    async def list_branches(self) -> list[str]:
        return [self.default_branch]

    async def create_pull_request(
        self,
        *,
        title: str,
        body: str,
        head_branch: str,
        base_branch: str,
    ) -> GitHubPullRequestResult:
        _ = (title, body)
        return GitHubPullRequestResult(
            number=1,
            html_url=f"https://github.com/{self.owner}/{self.repo}/pull/1",
            state="open_mock",
            head_branch=head_branch,
            base_branch=base_branch,
            is_mock=True,
        )

    async def get_pull_request(self, pr_number: int) -> dict[str, Any]:
        return {
            "number": pr_number,
            "state": "open_mock",
            "merged": False,
            "html_url": f"https://github.com/{self.owner}/{self.repo}/pull/{pr_number}",
            "review_count": 0,
            "is_mock": True,
        }
