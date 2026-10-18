"""Pytest fixtures for Resume Buddy tests."""

import os
from pathlib import Path
import pytest


@pytest.fixture
def temp_dir(tmp_path: Path) -> Path:
    """Fixture providing a temporary directory."""
    return tmp_path


@pytest.fixture
def sample_config_yaml(tmp_path: Path) -> Path:
    """Fixture creating a temporary config.yaml file."""
    yaml_content = """
app:
  name: "Test Resume Buddy"
  target_field: "Cloud Systems"
  state_db_path: "test_state.db"

google_docs:
  headings:
    projects: "Selected Projects"
    skills: "Technical Skills"

github:
  skip_forks: false
  skip_archived: true
  max_repos_to_scan: 10

llm:
  provider: "fake"
  model: "fake-model"
  max_retries: 1
  retry_delay_seconds: 0.1

email:
  subject_prefix: "[Test]"
  send_error_notifications: false
"""
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml_content.strip(), encoding="utf-8")
    return config_file


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch):
    """Ensure environment variables don't leak between tests."""
    vars_to_clear = [
        "GITHUB_USERNAME",
        "GITHUB_TOKEN",
        "GOOGLE_DOC_ID",
        "GOOGLE_SERVICE_ACCOUNT_JSON",
        "GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT",
        "GEMINI_API_KEY",
        "MISTRAL_API_KEY",
        "MISTRAL_MODEL",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "NOTIFICATION_EMAIL",
        "TARGET_FIELD",
        "APP_NAME",
        "STATE_DB_PATH",
    ]
    for var in vars_to_clear:
        monkeypatch.delenv(var, raising=False)
