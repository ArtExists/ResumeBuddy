"""Unit tests for SQLite state management."""

from pathlib import Path
import pytest
from resume_buddy.github_client import Repository
from resume_buddy.state import StateManager


@pytest.fixture
def state_mgr(tmp_path: Path) -> StateManager:
    """Fixture providing a fresh StateManager with an isolated database."""
    db_file = tmp_path / "test_state.db"
    return StateManager(db_file)


def test_state_initialization(state_mgr: StateManager):
    """Test that a newly initialized state is empty."""
    assert state_mgr.is_initialized() is False
    assert state_mgr.get_seen_repo_ids() == set()
    assert state_mgr.get_last_run() is None


def test_record_and_retrieve_repositories(state_mgr: StateManager):
    """Test recording seen repositories and verifying seen repo IDs."""
    repos = [
        Repository(id=1, name="repo-one", full_name="user/repo-one", html_url="https://github.com/user/repo-one"),
        Repository(id=2, name="repo-two", full_name="user/repo-two", html_url="https://github.com/user/repo-two"),
    ]

    state_mgr.record_repositories(repos, is_baseline=True)

    assert state_mgr.is_initialized() is True
    seen = state_mgr.get_seen_repo_ids()
    assert seen == {1, 2}


def test_record_run_and_get_last_run(state_mgr: StateManager):
    """Test tracking application run history."""
    run_id1 = state_mgr.record_run(status="SUCCESS", new_repos_count=0, details="Baseline established")
    assert run_id1 > 0

    run_id2 = state_mgr.record_run(status="SUCCESS", new_repos_count=3, details="Found 3 new projects")
    assert run_id2 > run_id1

    last_run = state_mgr.get_last_run()
    assert last_run is not None
    assert last_run["id"] == run_id2
    assert last_run["status"] == "SUCCESS"
    assert last_run["new_repos_count"] == 3


def test_reset_state(state_mgr: StateManager):
    """Test resetting state clears all recorded data."""
    repos = [
        Repository(id=10, name="demo", full_name="user/demo", html_url="https://github.com/user/demo"),
    ]
    state_mgr.record_repositories(repos)
    state_mgr.record_run(status="SUCCESS", new_repos_count=1)

    assert state_mgr.is_initialized() is True

    state_mgr.reset_state()

    assert state_mgr.is_initialized() is False
    assert state_mgr.get_seen_repo_ids() == set()
    assert state_mgr.get_last_run() is None
