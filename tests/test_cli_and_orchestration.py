"""Integration tests for Resume Buddy orchestration and CLI commands."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from resume_buddy.agents.llm import FakeLLMProvider
from resume_buddy.cli import main as cli_main
from resume_buddy.config import Config, GitHubConfig, GoogleDocsConfig, LLMConfig, SMTPConfig
from resume_buddy.docs_client import GoogleDocsClient, GoogleDocsError, ResumeDocument
from resume_buddy.github_client import GitHubClient, Repository
from resume_buddy.main import ResumeBuddyOrchestrator
from resume_buddy.state import StateManager


@pytest.fixture
def mock_orchestrator_setup(tmp_path: Path):
    """Fixture configuring an orchestrator with mocked services and isolated SQLite."""
    db_file = tmp_path / "orchestrator_test.db"
    creds_file = tmp_path / "creds.json"
    creds_file.write_text("{}", encoding="utf-8")

    cfg = Config(
        app={"target_field": "Cloud Systems", "state_db_path": str(db_file)},
        google_docs={
            "doc_id": "test_doc_abc",
            "service_account_file": str(creds_file),
            "projects_heading": "Projects",
            "skills_heading": "Skills",
        },
        github={"username": "testdev", "token": "ghp_mocktoken"},
        llm={"provider": "fake", "api_key": "fake_key"},
        email={
            "user": "sender@test.com",
            "password": "pwd",
            "notification_email": "receiver@test.com",
        },
    )

    state_mgr = StateManager(db_file)

    mock_docs = MagicMock(spec=GoogleDocsClient)
    mock_docs.fetch_resume.return_value = ResumeDocument(
        document_id="test_doc_abc",
        title="Test Developer Resume",
        full_text="Skills: Python, Docker. Projects: Old Service.",
        sections={"skills": "Python, Docker", "projects": "Old Service"},
    )

    mock_gh = MagicMock(spec=GitHubClient)
    initial_repo = Repository(
        id=1001,
        name="initial-project",
        full_name="testdev/initial-project",
        html_url="https://github.com/testdev/initial-project",
        languages={"Python": 12000},
        readme="# Initial Project",
    )
    mock_gh.list_repositories.return_value = [initial_repo]
    mock_gh.enrich_repository.side_effect = lambda r: r

    update_json = json.dumps({
        "projects": [
            {
                "project_name": "new-project",
                "repo_url": "https://github.com/testdev/new-project",
                "bullets": ["Engineered new system using Go."],
                "technologies_used": ["Go"],
            }
        ],
        "new_skills": ["Go"],
    })
    trend_json = json.dumps({
        "field": "Cloud Systems",
        "trends": [
            {
                "trend_title": "Wasm Microservices",
                "description": "Adoption of WebAssembly.",
                "relevance_to_field": "Fast cold starts.",
                "key_technologies": ["Wasm"],
            }
        ],
        "suggested_domains": [
            {
                "domain_name": "Distributed Storage",
                "why_worth_exploring": "Valuable niche.",
                "suggested_project_ideas": ["Build key-value store."],
            }
        ],
        "recommended_projects": [
            {
                "title": "Distributed KV Engine",
                "difficulty": "Core",
                "estimated_time": "1-2 weeks",
                "description": "High-throughput replicated storage system in Go.",
                "why_it_helps_resume": "Demonstrates distributed storage architecture.",
                "technologies_to_use": ["Go", "Raft"]
            },
            {
                "title": "Cloud Metric Aggregator",
                "difficulty": "Core",
                "estimated_time": "1-2 weeks",
                "description": "Distributed time-series telemetry collector.",
                "why_it_helps_resume": "Highlights systems observability at scale.",
                "technologies_to_use": ["Rust", "Prometheus"]
            },
            {
                "title": "HTTP Header Inspector CLI",
                "difficulty": "Easy",
                "estimated_time": "1-2 days",
                "description": "Terminal tool for analyzing HTTP/3 headers.",
                "why_it_helps_resume": "Demonstrates networking and CLI development.",
                "technologies_to_use": ["Python", "click"]
            }
        ],
    })
    ats_json = json.dumps({
        "target_field": "Cloud Systems",
        "overall_ats_score": 90,
        "optimized_bullets": [
            {
                "original_description": "Projects: Old Service.",
                "ats_optimized_description": "Engineered high-concurrency microservice handling 50k requests/min with sub-10ms response time.",
                "action_verb": "Engineered",
                "keywords_matched": ["Microservices", "Concurrency", "High Throughput"],
                "ats_impact_rationale": "Added action verb and quantified performance throughput."
            }
        ],
        "top_recommended_keywords": ["Kubernetes", "gRPC", "Docker"],
        "formatting_recommendations": ["Use standard bullet points."]
    })

    def mock_llm_handler(prompt: str) -> str:
        if "NEW GITHUB REPOSITORIES TO ADD" in prompt:
            return update_json
        elif "TARGET CAREER FIELD" in prompt and "CURRENT CANDIDATE SKILLS" in prompt:
            return trend_json
        elif "TARGET CAREER ROLE" in prompt or "CANDIDATE RESUME TEXT" in prompt:
            return ats_json
        return "{}"

    fake_llm = FakeLLMProvider(handler=mock_llm_handler)

    mock_emailer = MagicMock()
    mock_emailer.render_report.return_value = ("<h1>Report</h1>", "Report")
    mock_emailer.render_error.return_value = ("<h1>Error</h1>", "Error")
    mock_emailer.send_email.return_value = True

    orchestrator = ResumeBuddyOrchestrator(
        config=cfg,
        docs_client=mock_docs,
        github_client=mock_gh,
        state_manager=state_mgr,
        llm_provider=fake_llm,
        emailer=mock_emailer,
    )

    return orchestrator, state_mgr, mock_docs, mock_gh, fake_llm, mock_emailer, cfg


def test_orchestrator_first_run_establishes_baseline(mock_orchestrator_setup):
    """Test first run: records existing repos as baseline and reports 0 new repos."""
    orchestrator, state_mgr, mock_docs, mock_gh, fake_llm, mock_emailer, _ = mock_orchestrator_setup

    result = orchestrator.run(dry_run=True, include_existing=False)

    assert result["status"] == "SUCCESS"
    assert result["is_first_run"] is True
    assert result["new_repos_count"] == 0
    assert result["dry_run"] is True

    # Baseline stored in state
    assert state_mgr.get_seen_repo_ids() == {1001}
    # Email send called with dry_run=True
    mock_emailer.send_email.assert_called_once()
    assert mock_emailer.send_email.call_args[1]["dry_run"] is True


def test_orchestrator_subsequent_run_with_new_repo(mock_orchestrator_setup):
    """Test subsequent run discovers new repo, calls Update Agent, and emails report."""
    orchestrator, state_mgr, mock_docs, mock_gh, fake_llm, mock_emailer, _ = mock_orchestrator_setup

    # Pre-populate state with baseline
    state_mgr.record_repositories([
        Repository(id=1001, name="initial-project", full_name="testdev/initial-project", html_url="url"),
    ], is_baseline=True)

    # GitHub returns baseline + new repo
    new_repo = Repository(
        id=2002,
        name="new-project",
        full_name="testdev/new-project",
        html_url="https://github.com/testdev/new-project",
        languages={"Go": 8000},
        readme="# New Project",
    )
    mock_gh.list_repositories.return_value = [
        Repository(id=1001, name="initial-project", full_name="testdev/initial-project", html_url="url"),
        new_repo,
    ]

    result = orchestrator.run(dry_run=False)

    assert result["status"] == "SUCCESS"
    assert result["is_first_run"] is False
    assert result["new_repos_count"] == 1
    assert result["new_skills_count"] == 1

    # Both repos now tracked in state
    assert state_mgr.get_seen_repo_ids() == {1001, 2002}
    mock_emailer.send_email.assert_called_once()
    assert mock_emailer.send_email.call_args[1]["dry_run"] is False


def test_orchestrator_error_triggers_alert_notification(mock_orchestrator_setup):
    """Test failure in a client triggers error notification and records FAILED run."""
    orchestrator, state_mgr, mock_docs, _, _, mock_emailer, _ = mock_orchestrator_setup

    mock_docs.fetch_resume.side_effect = GoogleDocsError("Simulated Google API outage")

    with pytest.raises(GoogleDocsError):
        orchestrator.run(dry_run=False)

    # Verify error email was dispatched
    mock_emailer.render_error.assert_called_once()
    mock_emailer.send_email.assert_called_once()
    assert "Google Docs Fetch" in mock_emailer.send_email.call_args[0][0]

    # Verify run recorded as FAILED
    last_run = state_mgr.get_last_run()
    assert last_run is not None
    assert last_run["status"] == "FAILED"


def test_cli_summary_command(tmp_path: Path):
    """Test 'summary' CLI command prints state info."""
    db_file = tmp_path / "cli_summary.db"
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(f"""
app:
  state_db_path: "{str(db_file).replace(chr(92), '/')}"
""", encoding="utf-8")

    exit_code = cli_main(["--config", str(yaml_file), "summary"])
    assert exit_code == 0


def test_cli_reset_state_command(tmp_path: Path):
    """Test 'reset-state' CLI command clears database."""
    db_file = tmp_path / "cli_reset.db"
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(f"""
app:
  state_db_path: "{str(db_file).replace(chr(92), '/')}"
""", encoding="utf-8")

    state_mgr = StateManager(db_file)
    state_mgr.record_repositories([
        Repository(id=99, name="demo", full_name="user/demo", html_url="url"),
    ])
    assert state_mgr.is_initialized() is True

    exit_code = cli_main(["--config", str(yaml_file), "reset-state"])
    assert exit_code == 0
    assert state_mgr.is_initialized() is False

    # Also test the 'clear-instance' command alias
    state_mgr.record_repositories([
        Repository(id=100, name="demo2", full_name="user/demo2", html_url="url2"),
    ])
    assert state_mgr.is_initialized() is True

    exit_code_clear = cli_main(["--config", str(yaml_file), "clear-instance"])
    assert exit_code_clear == 0
    assert state_mgr.is_initialized() is False


@patch("resume_buddy.main.GoogleDocsClient")
@patch("resume_buddy.main.GitHubClient")
@patch("resume_buddy.main.get_llm_provider")
def test_cli_run_dry_run_end_to_end_against_mocked_services(
    mock_get_llm,
    mock_gh_class,
    mock_docs_class,
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
):
    """End-to-end test proving 'python -m resume_buddy.cli run --dry-run' works against mocked services."""
    db_file = tmp_path / "cli_e2e.db"
    yaml_file = tmp_path / "config.yaml"
    creds_file = tmp_path / "creds.json"
    creds_file.write_text("{}", encoding="utf-8")

    yaml_file.write_text(f"""
app:
  target_field: "AI Engineering"
  state_db_path: "{str(db_file).replace(chr(92), '/')}"
google_docs:
  doc_id: "doc_mock_123"
  service_account_file: "{str(creds_file).replace(chr(92), '/')}"
github:
  username: "testuser"
  token: "ghp_mock"
llm:
  provider: "fake"
  api_key: "ai_mock"
email:
  notification_email: "test@example.com"
""", encoding="utf-8")

    # Configure mocked Google Docs client
    mock_docs_inst = MagicMock()
    mock_docs_inst.fetch_resume.return_value = ResumeDocument(
        document_id="doc_mock_123",
        title="Mock Resume",
        full_text="Skills: Python, PyTorch. Projects: None.",
        sections={"skills": "Python, PyTorch"},
    )
    mock_docs_class.return_value = mock_docs_inst

    # Configure mocked GitHub client
    mock_gh_inst = MagicMock()
    mock_repo = Repository(
        id=777,
        name="rag-search-agent",
        full_name="testuser/rag-search-agent",
        html_url="https://github.com/testuser/rag-search-agent",
        description="Retrieval Augmented Generation agent with Qdrant",
        languages={"Python": 15000},
        readme="# RAG Agent",
    )
    mock_gh_inst.list_repositories.return_value = [mock_repo]
    mock_gh_inst.enrich_repository.return_value = mock_repo
    mock_gh_class.return_value = mock_gh_inst

    # Configure mocked LLM
    update_json = json.dumps({
        "projects": [
            {
                "project_name": "rag-search-agent",
                "repo_url": "https://github.com/testuser/rag-search-agent",
                "bullets": [
                    "Engineered low-latency RAG system integrating Qdrant vector database and Gemini.",
                    "Improved document retrieval precision by 35% through hybrid dense-sparse search."
                ],
                "technologies_used": ["Python", "Qdrant", "Gemini"]
            }
        ],
        "new_skills": ["Qdrant Vector DB", "RAG Pipeline Design"]
    })
    trend_json = json.dumps({
        "field": "AI Engineering",
        "trends": [
            {
                "trend_title": "Compound AI Systems",
                "description": "Shift from single LLM calls to multi-agent orchestrations.",
                "relevance_to_field": "Critical architectural pattern for production agents.",
                "key_technologies": ["LangGraph", "LlamaIndex"]
            }
        ],
        "suggested_domains": [
            {
                "domain_name": "Agentic Evaluation Frameworks",
                "why_worth_exploring": "Ensuring reliability in production AI agents.",
                "suggested_project_ideas": ["Build an automated benchmark suite for agent outputs."]
            }
        ]
    })
    ats_json = json.dumps({
        "target_field": "AI Engineering",
        "overall_ats_score": 95,
        "optimized_bullets": [
            {
                "original_description": "Worked on AI pipeline.",
                "ats_optimized_description": "Architected low-latency RAG vector indexing pipeline with Qdrant, cutting retrieval time by 40%.",
                "action_verb": "Architected",
                "keywords_matched": ["RAG", "Vector Search", "Qdrant"],
                "ats_impact_rationale": "Injected strong action verb and quantified latency."
            }
        ],
        "top_recommended_keywords": ["LangChain", "Vector Embeddings"],
        "formatting_recommendations": ["Use standard formatting."]
    })

    def mock_cli_llm_handler(prompt: str) -> str:
        if "NEW GITHUB REPOSITORIES TO ADD" in prompt:
            return update_json
        elif "TARGET CAREER FIELD" in prompt and "CURRENT CANDIDATE SKILLS" in prompt:
            return trend_json
        elif "TARGET CAREER ROLE" in prompt or "CANDIDATE RESUME TEXT" in prompt:
            return ats_json
        return "{}"

    fake_llm = FakeLLMProvider(handler=mock_cli_llm_handler)
    mock_get_llm.return_value = fake_llm

    # Run CLI command with --include-existing so it treats our mock repo as new
    exit_code = cli_main(["--config", str(yaml_file), "run", "--dry-run", "--include-existing"])
    assert exit_code == 0

    captured = capsys.readouterr().out
    assert "[DRY RUN] EMAIL PREVIEW" in captured
    assert "rag-search-agent" in captured
    assert "Compound AI Systems" in captured
    assert "Execution completed successfully!" in captured
