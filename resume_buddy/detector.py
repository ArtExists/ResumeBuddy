"""Pure deterministic detector for comparing current GitHub repositories against SQLite state."""

from __future__ import annotations

import logging
from typing import Sequence
from pydantic import BaseModel, Field

from resume_buddy.github_client import Repository
from resume_buddy.state import StateManager

logger = logging.getLogger(__name__)


class DetectionResult(BaseModel):
    """Result of diffing current repositories against stored state."""
    is_first_run: bool = False
    new_repositories: list[Repository] = Field(default_factory=list)
    baseline_repositories: list[Repository] = Field(default_factory=list)

    @property
    def has_new_repos(self) -> bool:
        """Return True if any new repositories were discovered."""
        return len(self.new_repositories) > 0


class RepositoryDetector:
    """Detects new repositories without using LLM."""

    def __init__(self, state_manager: StateManager) -> None:
        self.state_manager = state_manager

    def detect(
        self,
        current_repos: Sequence[Repository],
        include_existing: bool = False,
    ) -> DetectionResult:
        """Diff current repositories against SQLite state.
        
        Rules:
        - If include_existing is True, treat ALL current repositories as new,
          regardless of whether this is the first run or a subsequent run.
        - On first run without include_existing, store all existing repos as baseline
          and do NOT treat as new.
        - On subsequent runs without include_existing, any repo not in seen_repositories
          is flagged as new.
        """
        is_first_run = not self.state_manager.is_initialized()

        if include_existing:
            logger.info(
                "include_existing=True: Treating all %d repositories as new (is_first_run=%s).",
                len(current_repos),
                is_first_run,
            )
            if is_first_run:
                self.state_manager.record_repositories(current_repos, is_baseline=False)
            return DetectionResult(
                is_first_run=is_first_run,
                new_repositories=list(current_repos),
                baseline_repositories=[],
            )

        if is_first_run:
            logger.info(
                "Establishing baseline with %d existing repositories. None marked as new.",
                len(current_repos),
            )
            self.state_manager.record_repositories(current_repos, is_baseline=True)
            return DetectionResult(
                is_first_run=True,
                new_repositories=[],
                baseline_repositories=list(current_repos),
            )

        # Subsequent run without include_existing
        seen_ids = self.state_manager.get_seen_repo_ids()
        new_repos = [repo for repo in current_repos if repo.id not in seen_ids]

        logger.info(
            "Subsequent run: %d current repos, %d already seen, %d new.",
            len(current_repos),
            len(seen_ids),
            len(new_repos),
        )

        return DetectionResult(
            is_first_run=False,
            new_repositories=new_repos,
            baseline_repositories=[],
        )
