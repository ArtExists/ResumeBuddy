"""Unit tests for GitHub API client."""

import pytest
import httpx
from resume_buddy.config import GitHubConfig
from resume_buddy.github_client import (
    GitHubClient,
    GitHubAuthError,
    GitHubRateLimitError,
    GitHubError,
    Repository,
)


@pytest.fixture
def sample_github_repos_payload():
    """Sample GitHub API /users/{username}/repos JSON payload."""
    return [
        {
            "id": 101,
            "name": "fast-api-service",
            "full_name": "octocat/fast-api-service",
            "html_url": "https://github.com/octocat/fast-api-service",
            "description": "High performance async REST service",
            "fork": False,
            "archived": False,
            "default_branch": "main",
            "topics": ["python", "api"],
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-10T00:00:00Z",
        },
        {
            "id": 102,
            "name": "forked-repo",
            "full_name": "octocat/forked-repo",
            "html_url": "https://github.com/octocat/forked-repo",
            "description": "Forked project",
            "fork": True,
            "archived": False,
            "default_branch": "main",
            "topics": [],
            "created_at": "2024-01-02T00:00:00Z",
            "updated_at": "2024-01-12T00:00:00Z",
        },
        {
            "id": 103,
            "name": "archived-tool",
            "full_name": "octocat/archived-tool",
            "html_url": "https://github.com/octocat/archived-tool",
            "description": "Deprecated archive",
            "fork": False,
            "archived": True,
            "default_branch": "main",
            "topics": [],
            "created_at": "2023-01-01T00:00:00Z",
            "updated_at": "2023-05-01T00:00:00Z",
        },
        {
            "id": 104,
            "name": "cloud-infra-cdk",
            "full_name": "octocat/cloud-infra-cdk",
            "html_url": "https://github.com/octocat/cloud-infra-cdk",
            "description": "IaC deployment templates",
            "fork": False,
            "archived": False,
            "default_branch": "main",
            "topics": ["typescript", "cdk"],
            "created_at": "2024-02-01T00:00:00Z",
            "updated_at": "2024-02-10T00:00:00Z",
        },
    ]


def test_list_repositories_filters_forks_and_archived(sample_github_repos_payload):
    """Test that list_repositories filters out forks and archived repositories."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert "/users/octocat/repos" in str(request.url)
        return httpx.Response(200, json=sample_github_repos_payload)

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)

    cfg = GitHubConfig(username="octocat", skip_forks=True, skip_archived=True)
    gh = GitHubClient(config=cfg, client=mock_client)

    repos = gh.list_repositories()
    assert len(repos) == 2
    repo_names = [r.name for r in repos]
    assert "fast-api-service" in repo_names
    assert "cloud-infra-cdk" in repo_names
    assert "forked-repo" not in repo_names
    assert "archived-tool" not in repo_names


def test_list_repositories_respects_max_limit(sample_github_repos_payload):
    """Test that max_repos_to_scan limit is respected."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=sample_github_repos_payload)

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)

    cfg = GitHubConfig(username="octocat", max_repos_to_scan=1)
    gh = GitHubClient(config=cfg, client=mock_client)

    repos = gh.list_repositories()
    assert len(repos) == 1
    assert repos[0].name == "fast-api-service"


def test_fetch_readme_and_languages():
    """Test fetching README text and language breakdown for a repository."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/readme" in url:
            return httpx.Response(200, text="# Fast API Service\nProduction ready.")
        elif "/languages" in url:
            return httpx.Response(200, json={"Python": 25000, "Dockerfile": 800})
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)

    gh = GitHubClient(config=GitHubConfig(username="octocat"), client=mock_client)
    repo = Repository(
        id=101,
        name="fast-api-service",
        full_name="octocat/fast-api-service",
        html_url="https://github.com/octocat/fast-api-service",
    )

    enriched = gh.enrich_repository(repo)
    assert "# Fast API Service" in enriched.readme
    assert enriched.languages == {"Python": 25000, "Dockerfile": 800}
    assert enriched.primary_language == "Python"


def test_github_auth_error_on_401():
    """Test that HTTP 401 raises GitHubAuthError."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)

    gh = GitHubClient(config=GitHubConfig(username="octocat", token="bad_token"), client=mock_client)
    with pytest.raises(GitHubAuthError):
        gh.list_repositories()


def test_github_rate_limit_error_on_403():
    """Test that HTTP 403 with rate limit message raises GitHubRateLimitError."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="API rate limit exceeded")

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)

    gh = GitHubClient(config=GitHubConfig(username="octocat"), client=mock_client)
    with pytest.raises(GitHubRateLimitError):
        gh.list_repositories()


def test_missing_username_raises_value_error():
    """Test that unconfigured username raises ValueError."""
    gh = GitHubClient(config=GitHubConfig(username=""))
    with pytest.raises(ValueError, match="GitHub username must be specified"):
        gh.list_repositories()
