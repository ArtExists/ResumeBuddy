"""Tests for Streamlit app syntax, imports, and pipeline execution."""

import importlib
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from app import run_pipeline
from resume_buddy.config import AppConfig, Config, GitHubConfig, GoogleDocsConfig, LLMConfig, SMTPConfig
from resume_buddy.docs_client import ResumeDocument
from resume_buddy.github_client import Repository


def test_app_imports_and_structure():
    """Verify that app.py can be parsed and imported without syntax errors."""
    spec = importlib.util.find_spec("app")
    assert spec is not None, "app module must be findable"


@patch("app.Emailer")
@patch("app.ATSAgent")
@patch("app.TrendAgent")
@patch("app.ResumeUpdateAgent")
@patch("app.GitHubClient")
def test_run_pipeline_with_uploaded_resume(
    mock_gh_cls,
    mock_update_cls,
    mock_trend_cls,
    mock_ats_cls,
    mock_emailer_cls,
    tmp_path: Path,
):
    """Verify run_pipeline executes cleanly with an uploaded ResumeDocument without contacting Google Docs."""
    db_file = tmp_path / "test_app.db"
    cfg = Config(
        app=AppConfig(target_field="Distributed Systems", state_db_path=str(db_file)),
        github=GitHubConfig(username="testdev", token="ghp_test"),
        llm=LLMConfig(provider="fake", api_key="fake_key"),
        email=SMTPConfig(notification_email="dev@example.com"),
    )

    mock_gh = MagicMock()
    mock_gh.list_repositories.return_value = []
    mock_gh_cls.return_value = mock_gh

    mock_update = MagicMock()
    mock_update.generate_update.return_value = MagicMock(projects=[], new_skills=[])
    mock_update_cls.return_value = mock_update

    mock_trend = MagicMock()
    mock_trend.research_trends.return_value = MagicMock(field="Distributed Systems", trends=[], suggested_domains=[], recommended_projects=[])
    mock_trend_cls.return_value = mock_trend

    mock_ats = MagicMock()
    mock_ats.optimize_resume_descriptions.return_value = MagicMock(overall_ats_score=85, optimized_bullets=[], top_recommended_keywords=[])
    mock_ats_cls.return_value = mock_ats

    mock_emailer = MagicMock()
    mock_emailer.render_report.return_value = ("<html>test</html>", "plain test")
    mock_emailer_cls.return_value = mock_emailer

    status_container = MagicMock()

    uploaded_doc = ResumeDocument(
        document_id="my_resume.pdf",
        title="my_resume",
        full_text="Skills: Rust, Raft, Distributed Systems. Experience: Backend Engineer.",
        sections={"skills": "Rust, Raft", "experience": "Backend Engineer"},
    )

    results = run_pipeline(
        cfg=cfg,
        include_existing=False,
        send_email=False,
        status_container=status_container,
        resume_doc=uploaded_doc,
        resume_source="Upload Resume (PDF / DOCX)",
    )

    assert results["resume_source"] == "Upload Resume (PDF / DOCX)"
    assert results["resume_doc"].title == "my_resume"
    assert results["email_sent"] is False
    assert results["target_field"] == "Distributed Systems"
    status_container.info.assert_called()
