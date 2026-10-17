"""Unit tests for pure-code repository detector."""

from pathlib import Path
import pytest
from resume_buddy.github_client import Repository
from resume_buddy.state import StateManager
from resume_buddy.detector import RepositoryDetector


@pytest.fixture
def test_detector_setup(tmp_path: Path):
    """Setup a StateManager and RepositoryDetector in an isolated database."""
    db_file = tmp_path / "detector_test.db"
    state_mgr = StateManager(db_file)
    detector = RepositoryDetector(state_mgr)
    return state_mgr, detector


def test_first_run_establishes_baseline_without_new_repos(test_detector_setup):
    """On first run, store existing repos as baseline and do NOT treat as new."""
    state_mgr, detector = test_detector_setup

    initial_repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
        Repository(id=102, name="proj-b", full_name="user/proj-b", html_url="https://github.com/user/proj-b"),
    ]

    result = detector.detect(initial_repos, include_existing=False)

    assert result.is_first_run is True
    assert result.has_new_repos is False
    assert len(result.new_repositories) == 0
    assert len(result.baseline_repositories) == 2

    # Verify state manager now records both repos as seen
    seen_ids = state_mgr.get_seen_repo_ids()
    assert seen_ids == {101, 102}


def test_first_run_with_include_existing_treats_all_as_new(test_detector_setup):
    """On first run with include_existing=True, mark all existing repos as new."""
    state_mgr, detector = test_detector_setup

    initial_repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
        Repository(id=102, name="proj-b", full_name="user/proj-b", html_url="https://github.com/user/proj-b"),
    ]

    result = detector.detect(initial_repos, include_existing=True)

    assert result.is_first_run is True
    assert result.has_new_repos is True
    assert len(result.new_repositories) == 2
    assert [r.id for r in result.new_repositories] == [101, 102]


def test_subsequent_run_with_no_new_repos(test_detector_setup):
    """On subsequent runs, return empty list when no new repositories exist."""
    state_mgr, detector = test_detector_setup

    repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
    ]

    # First run establishes baseline
    detector.detect(repos, include_existing=False)

    # Second run with identical repository set
    subsequent_result = detector.detect(repos)

    assert subsequent_result.is_first_run is False
    assert subsequent_result.has_new_repos is False
    assert len(subsequent_result.new_repositories) == 0


def test_subsequent_run_with_new_repo_detected(test_detector_setup):
    """On subsequent runs, detect newly created repositories."""
    state_mgr, detector = test_detector_setup

    baseline_repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
    ]
    # Establish baseline
    detector.detect(baseline_repos, include_existing=False)

    # Subsequent run has the baseline repo PLUS a brand new repo
    current_repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
        Repository(id=202, name="proj-new", full_name="user/proj-new", html_url="https://github.com/user/proj-new"),
    ]

    result = detector.detect(current_repos)

    assert result.is_first_run is False
    assert result.has_new_repos is True
    assert len(result.new_repositories) == 1
    assert result.new_repositories[0].id == 202
    assert result.new_repositories[0].name == "proj-new"


def test_subsequent_run_with_include_existing_treats_all_as_new(test_detector_setup):
    """On subsequent runs when include_existing=True, treat all current repositories as new."""
    state_mgr, detector = test_detector_setup

    repos = [
        Repository(id=101, name="proj-a", full_name="user/proj-a", html_url="https://github.com/user/proj-a"),
        Repository(id=102, name="proj-b", full_name="user/proj-b", html_url="https://github.com/user/proj-b"),
    ]

    # First run establishes baseline with 101 and 102
    detector.detect(repos, include_existing=False)
    assert len(state_mgr.get_seen_repo_ids()) == 2

    # Subsequent run WITH include_existing=True
    subsequent_result = detector.detect(repos, include_existing=True)

    assert subsequent_result.is_first_run is False
    assert subsequent_result.has_new_repos is True
    assert len(subsequent_result.new_repositories) == 2
    assert [r.id for r in subsequent_result.new_repositories] == [101, 102]
