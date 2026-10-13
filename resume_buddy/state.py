"""SQLite state management for tracking seen repositories and run history."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Optional, Sequence
from resume_buddy.github_client import Repository

logger = logging.getLogger(__name__)


class StateManager:
    """Manages persistent SQLite state for Resume Buddy."""

    def __init__(self, db_path: str | Path = "resume_buddy.db") -> None:
        self.db_path = Path(db_path)
        # Ensure parent directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Create and return a database connection with row factory enabled."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Initialize database schema if tables do not exist."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_repositories (
                    repo_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    html_url TEXT,
                    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_baseline BOOLEAN DEFAULT 0
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS run_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT NOT NULL,
                    new_repos_count INTEGER DEFAULT 0,
                    details TEXT
                )
                """
            )
            conn.commit()

    def is_initialized(self) -> bool:
        """Return True if any repositories or prior runs are recorded."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM seen_repositories")
            repo_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM run_history")
            run_count = cursor.fetchone()[0]
            return (repo_count > 0) or (run_count > 0)

    def get_seen_repo_ids(self) -> set[int]:
        """Return a set of all repository IDs that have already been seen."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT repo_id FROM seen_repositories")
            rows = cursor.fetchall()
            return {row["repo_id"] for row in rows}

    def record_repositories(
        self,
        repos: Sequence[Repository],
        is_baseline: bool = False,
    ) -> None:
        """Insert or update repositories in the database."""
        if not repos:
            return

        with self._get_connection() as conn:
            cursor = conn.cursor()
            for repo in repos:
                cursor.execute(
                    """
                    INSERT INTO seen_repositories (repo_id, name, full_name, html_url, is_baseline)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(repo_id) DO UPDATE SET
                        last_seen_at = CURRENT_TIMESTAMP,
                        name = excluded.name,
                        full_name = excluded.full_name,
                        html_url = excluded.html_url
                    """,
                    (
                        repo.id,
                        repo.name,
                        repo.full_name,
                        repo.html_url,
                        1 if is_baseline else 0,
                    ),
                )
            conn.commit()

    def record_run(
        self,
        status: str,
        new_repos_count: int = 0,
        details: str = "",
    ) -> int:
        """Record an execution run and return the inserted run ID."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO run_history (status, new_repos_count, details)
                VALUES (?, ?, ?)
                """,
                (status, new_repos_count, details),
            )
            conn.commit()
            return cursor.lastrowid or 0

    def get_last_run(self) -> Optional[dict[str, Any]]:
        """Return details of the most recent execution run."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, run_at, status, new_repos_count, details
                FROM run_history
                ORDER BY id DESC LIMIT 1
                """
            )
            row = cursor.fetchone()
            if not row:
                return None
            return dict(row)

    def reset_state(self) -> None:
        """Clear all stored state (repositories and run history)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM seen_repositories")
            cursor.execute("DELETE FROM run_history")
            conn.commit()
        logger.info("Database state has been reset.")
