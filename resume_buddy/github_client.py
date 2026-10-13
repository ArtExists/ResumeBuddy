"""GitHub API client for listing repositories and retrieving READMEs and languages."""

from __future__ import annotations

import logging
import time
from typing import Any, Optional
import httpx
from pydantic import BaseModel, Field

from resume_buddy.config import GitHubConfig

logger = logging.getLogger(__name__)


class GitHubError(Exception):
    """Base exception for GitHub API interactions."""
    pass


class GitHubAuthError(GitHubError):
    """Raised on invalid GitHub token or unauthorized requests."""
    pass


class GitHubRateLimitError(GitHubError):
    """Raised when GitHub API rate limit is exceeded."""
    pass


class Repository(BaseModel):
    """Structured representation of a GitHub repository."""
    id: int
    name: str
    full_name: str
    html_url: str
    description: Optional[str] = ""
    created_at: str = ""
    updated_at: str = ""
    fork: bool = False
    archived: bool = False
    default_branch: str = "main"
    languages: dict[str, int] = Field(default_factory=dict)
    readme: Optional[str] = ""
    topics: list[str] = Field(default_factory=list)

    @property
    def primary_language(self) -> Optional[str]:
        """Return the language with the highest byte count, if any."""
        if not self.languages:
            return None
        return max(self.languages.items(), key=lambda item: item[1])[0]


class GitHubClient:
    """Client for interacting with the GitHub REST API."""

    BASE_URL = "https://api.github.com"

    def __init__(
        self,
        config: Optional[GitHubConfig] = None,
        client: Optional[httpx.Client] = None,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
    ) -> None:
        self.config = config or GitHubConfig()
        self._external_client = client
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

    def _get_headers(self) -> dict[str, str]:
        """Build request headers for GitHub REST API."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ResumeBuddy-Scanner",
        }
        if self.config.token:
            headers["Authorization"] = f"Bearer {self.config.token}"
        return headers

    def _request_with_retry(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict[str, Any]] = None,
        custom_headers: Optional[dict[str, str]] = None,
    ) -> httpx.Response:
        """Execute HTTP request with exponential backoff retry on transient failures."""
        url = f"{self.BASE_URL}{endpoint}" if endpoint.startswith("/") else endpoint
        headers = self._get_headers()
        if custom_headers:
            headers.update(custom_headers)

        last_exception: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                if self._external_client:
                    resp = self._external_client.request(
                        method, url, params=params, headers=headers, timeout=15.0
                    )
                else:
                    with httpx.Client(timeout=15.0) as client:
                        resp = client.request(
                            method, url, params=params, headers=headers
                        )

                if resp.status_code == 401:
                    raise GitHubAuthError("Invalid GitHub token or authentication failed.")
                if resp.status_code == 403 and "rate limit" in resp.text.lower():
                    raise GitHubRateLimitError(f"GitHub API rate limit exceeded: {resp.text}")
                if resp.status_code == 404:
                    return resp
                if resp.status_code >= 500:
                    resp.raise_for_status()

                return resp

            except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                last_exception = exc
                logger.warning(
                    "GitHub API request %s %s failed (attempt %d/%d): %s",
                    method,
                    endpoint,
                    attempt,
                    self.max_retries,
                    exc,
                )

            if attempt < self.max_retries:
                time.sleep(self.backoff_factor ** attempt)

        raise GitHubError(
            f"GitHub request {method} {endpoint} failed after {self.max_retries} attempts: {last_exception}"
        ) from last_exception

    def list_repositories(self, username: Optional[str] = None) -> list[Repository]:
        """Fetch repositories for the configured user, filtering forks and archived repos."""
        target_user = username or self.config.username
        if not target_user:
            raise ValueError("GitHub username must be specified.")

        logger.info("Listing repositories for GitHub user: %s", target_user)
        # If user has a token and matches target, we can call /user/repos to include private repos
        endpoint = f"/users/{target_user}/repos"
        params: dict[str, Any] = {
            "per_page": 100,
            "sort": "updated",
            "direction": "desc",
        }

        resp = self._request_with_retry("GET", endpoint, params=params)
        if resp.status_code == 404:
            raise GitHubError(f"GitHub user '{target_user}' was not found.")
        resp.raise_for_status()

        raw_repos: list[dict[str, Any]] = resp.json()
        repos: list[Repository] = []

        for item in raw_repos:
            if self.config.skip_forks and item.get("fork", False):
                continue
            if self.config.skip_archived and item.get("archived", False):
                continue

            repo = Repository(
                id=item["id"],
                name=item["name"],
                full_name=item["full_name"],
                html_url=item["html_url"],
                description=item.get("description") or "",
                created_at=item.get("created_at") or "",
                updated_at=item.get("updated_at") or "",
                fork=item.get("fork", False),
                archived=item.get("archived", False),
                default_branch=item.get("default_branch", "main"),
                topics=item.get("topics", []),
            )
            repos.append(repo)

            if len(repos) >= self.config.max_repos_to_scan:
                break

        return repos

    def fetch_readme(self, owner: str, repo: str) -> Optional[str]:
        """Fetch raw content of the repository README file."""
        endpoint = f"/repos/{owner}/{repo}/readme"
        headers = {"Accept": "application/vnd.github.raw+json"}
        resp = self._request_with_retry("GET", endpoint, custom_headers=headers)
        if resp.status_code == 404:
            return ""
        resp.raise_for_status()
        return resp.text

    def fetch_languages(self, owner: str, repo: str) -> dict[str, int]:
        """Fetch language byte distribution for a repository."""
        endpoint = f"/repos/{owner}/{repo}/languages"
        resp = self._request_with_retry("GET", endpoint)
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def enrich_repository(self, repo: Repository) -> Repository:
        """Fetch and attach README content and languages for a repository."""
        owner, repo_name = repo.full_name.split("/", 1)
        try:
            repo.readme = self.fetch_readme(owner, repo_name) or ""
        except Exception as e:
            logger.warning("Failed to fetch README for %s: %s", repo.full_name, e)
            repo.readme = ""

        try:
            repo.languages = self.fetch_languages(owner, repo_name)
        except Exception as e:
            logger.warning("Failed to fetch languages for %s: %s", repo.full_name, e)
            repo.languages = {}

        return repo
