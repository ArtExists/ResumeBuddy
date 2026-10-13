from github import Github, GithubException
from typing import List, Dict, Any, Optional

class GitHubScanner:
    """
    Scans a user's GitHub account for public/private repositories, filtering out forks and archived repos.
    """
    def __init__(self, token: str, username: str):
        self.token = token
        self.username = username
        self.client = Github(token)

    def fetch_user_repositories(self, include_private: bool = True, exclude_forks: bool = True) -> List[Dict[str, Any]]:
        """
        Fetches repositories and extracts relevant metadata for resume integration.
        """
        repos_data = []
        try:
            user = self.client.get_user(self.username) if self.username else self.client.get_user()
            repos = user.get_repos()

            for repo in repos:
                if exclude_forks and repo.fork:
                    continue
                if repo.archived:
                    continue
                
                # Fetch languages / tech stack
                languages = list(repo.get_languages().keys())
                topics = repo.get_topics()
                
                # Extract primary details
                repo_info = {
                    "id": repo.id,
                    "name": repo.name,
                    "full_name": repo.full_name,
                    "description": repo.description or "No description provided.",
                    "url": repo.html_url,
                    "homepage": repo.homepage,
                    "language": repo.language,
                    "languages": languages,
                    "topics": topics,
                    "stars": repo.stargazers_count,
                    "forks": repo.forks_count,
                    "created_at": repo.created_at.strftime("%Y-%m-%d") if repo.created_at else "",
                    "updated_at": repo.updated_at.strftime("%Y-%m-%d") if repo.updated_at else "",
                }
                repos_data.append(repo_info)

        except GithubException as e:
            raise RuntimeError(f"GitHub API Error: {e.status} - {e.data.get('message', str(e))}")

        return repos_data

    def filter_new_repositories(self, repos: List[Dict[str, Any]], synced_names: set) -> List[Dict[str, Any]]:
        """
        Returns repositories that have not yet been synced.
        """
        return [repo for repo in repos if repo["name"] not in synced_names]
