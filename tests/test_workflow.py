"""Tests validating GitHub Actions workflow configuration."""

from pathlib import Path
import yaml
import pytest


def test_github_actions_workflow_syntax():
    """Verify that the weekly sync workflow file exists and is valid YAML."""
    workflow_path = Path(".github/workflows/weekly_sync.yml")
    assert workflow_path.exists(), "weekly_sync.yml must exist"

    content = workflow_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)

    assert isinstance(parsed, dict)
    assert parsed.get("name") == "Resume Buddy Scheduled Sync"

    # Note: In standard PyYAML (YAML 1.1), unquoted 'on' is parsed as boolean True
    triggers = parsed.get("on") or parsed.get(True) or {}
    # Check weekly cron
    assert "schedule" in triggers
    schedules = triggers["schedule"]
    assert any("0 9 * * 1" in s.get("cron", "") for s in schedules)

    # Check workflow_dispatch
    assert "workflow_dispatch" in triggers

    # Check jobs
    jobs = parsed.get("jobs", {})
    assert "sync" in jobs
    sync_job = jobs["sync"]
    steps = sync_job.get("steps", [])
    step_names = [s.get("name") for s in steps]
    assert "Checkout repository" in step_names
    assert "Run Resume Buddy" in step_names
