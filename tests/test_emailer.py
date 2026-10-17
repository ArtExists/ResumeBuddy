"""Unit tests for email rendering and SMTP delivery."""

from unittest.mock import MagicMock, patch
import pytest
import smtplib

from resume_buddy.agents.ats_agent import (
    ATSOptimizationOutput,
    ATSOptimizedBullet,
)
from resume_buddy.agents.trend_agent import (
    DomainSuggestion,
    IndustryTrend,
    RecommendedProject,
    TrendResearchOutput,
)
from resume_buddy.agents.update_agent import ProjectBullet, ResumeUpdateOutput
from resume_buddy.config import SMTPConfig
from resume_buddy.emailer import (
    EmailAuthError,
    EmailDeliveryError,
    Emailer,
)


@pytest.fixture
def sample_update_data():
    """Sample resume update output with projects and skills."""
    return ResumeUpdateOutput(
        projects=[
            ProjectBullet(
                project_name="distributed-task-worker",
                repo_url="https://github.com/octocat/distributed-task-worker",
                bullets=[
                    "Engineered distributed task worker processing 10k events/sec.",
                    "Implemented zero-allocation memory pool in Go reducing GC pause by 40%.",
                ],
                technologies_used=["Go", "Redis", "Docker"],
            )
        ],
        new_skills=["Raft Consensus", "Go Concurrency"],
    )


@pytest.fixture
def sample_trend_data():
    """Sample trend agent research output."""
    return TrendResearchOutput(
        field="Cloud Architecture",
        trends=[
            IndustryTrend(
                trend_title="Serverless WebAssembly",
                description="Ultra-fast microVM cold starts using WASI.",
                relevance_to_field="Next-gen edge computing pattern.",
                key_technologies=["Wasm", "Rust"],
            )
        ],
        suggested_domains=[
            DomainSuggestion(
                domain_name="Edge Streaming Data",
                why_worth_exploring="High demand in financial feeds and IoT.",
                suggested_project_ideas=["Build real-time event pipeline with Quic protocol."],
            )
        ],
        recommended_projects=[
            RecommendedProject(
                title="Wasm Microservices Engine",
                difficulty="Core",
                estimated_time="1-2 weeks",
                description="High-performance edge proxy in Rust.",
                why_it_helps_resume="Highlights modern runtime architecture.",
                technologies_to_use=["Rust", "Wasmtime"],
            ),
            RecommendedProject(
                title="Distributed Cache Operator",
                difficulty="Core",
                estimated_time="1-2 weeks",
                description="Kubernetes operator managing Raft clusters.",
                why_it_helps_resume="Demonstrates container orchestration mastery.",
                technologies_to_use=["Go", "Kubernetes"],
            ),
            RecommendedProject(
                title="Wasm Profile CLI",
                difficulty="Easy",
                estimated_time="1-2 days",
                description="Fast command line profiler for wasm files.",
                why_it_helps_resume="Shows quick utility delivery and clean CLI design.",
                technologies_to_use=["Rust", "Clap"],
            ),
        ],
    )


@pytest.fixture
def sample_ats_data():
    """Sample ATS optimization output."""
    return ATSOptimizationOutput(
        target_field="Cloud Architecture",
        overall_ats_score=92,
        optimized_bullets=[
            ATSOptimizedBullet(
                original_description="Worked on our cloud infra and reduced downtime.",
                ats_optimized_description="Architected highly available multi-region Kubernetes cluster, slashing infrastructure downtime by 45%.",
                action_verb="Architected",
                keywords_matched=["Kubernetes", "Multi-Region", "High Availability"],
                ats_impact_rationale="Quantified downtime reduction and injected cloud infrastructure keywords.",
            )
        ],
        top_recommended_keywords=["Terraform", "Prometheus", "eBPF"],
        formatting_recommendations=["Use standard reverse chronological format."],
    )


def test_render_report_with_ats_data(sample_update_data, sample_trend_data, sample_ats_data):
    """Test rendering email report containing ATS-optimized resume descriptions."""
    cfg = SMTPConfig(notification_email="user@example.com")
    emailer = Emailer(config=cfg)

    html, text = emailer.render_report(
        update_data=sample_update_data,
        trend_data=sample_trend_data,
        ats_data=sample_ats_data,
        target_field="Cloud Architecture",
        run_time="2026-10-12 12:00:00",
    )

    # Check HTML
    assert "ATS-Optimized Resume Descriptions" in html
    assert "Score: 92/100" in html
    assert "Architected" in html
    assert "Terraform" in html

    # Check Plain Text
    assert "ATS-OPTIMIZED RESUME DESCRIPTIONS" in text
    assert "Score: 92/100" in text
    assert "Architected" in text
    assert "Terraform" in text


def test_render_report_with_new_projects(sample_update_data, sample_trend_data):
    """Test rendering email when new projects and trends are present."""
    cfg = SMTPConfig(notification_email="user@example.com")
    emailer = Emailer(config=cfg)

    html, text = emailer.render_report(
        update_data=sample_update_data,
        trend_data=sample_trend_data,
        target_field="Cloud Architecture",
        run_time="2026-10-12 12:00:00",
    )

    # Check HTML content
    assert "distributed-task-worker" in html
    assert "Engineered distributed task worker" in html
    assert "Raft Consensus" in html
    assert "Serverless WebAssembly" in html
    assert "Edge Streaming Data" in html
    assert "Wasm Microservices Engine" in html
    assert "Core Portfolio Project" in html
    assert "Wasm Profile CLI" in html
    assert "Quick / Easy Project" in html

    # Check plain-text content
    assert "distributed-task-worker" in text
    assert "+ Raft Consensus" in text
    assert "Serverless WebAssembly" in text
    assert "Wasm Microservices Engine" in text
    assert "CORE" in text
    assert "Wasm Profile CLI" in text
    assert "EASY" in text


def test_render_report_no_new_projects(sample_trend_data):
    """Test rendering email when NO new projects exist: must state 'No new projects found' and still include trends."""
    cfg = SMTPConfig(notification_email="user@example.com")
    emailer = Emailer(config=cfg)

    html, text = emailer.render_report(
        update_data=ResumeUpdateOutput(projects=[], new_skills=[]),
        trend_data=sample_trend_data,
        target_field="Cloud Architecture",
        run_time="2026-10-12 12:00:00",
    )

    # Both HTML and text must state no new projects found
    assert "No new projects found" in html
    assert "No new projects found" in text

    # Trends must still be present!
    assert "Serverless WebAssembly" in html
    assert "Serverless WebAssembly" in text


def test_render_error_template():
    """Test rendering the pipeline error alert email."""
    cfg = SMTPConfig(notification_email="user@example.com")
    emailer = Emailer(config=cfg)

    html, text = emailer.render_error(
        error_step="Google Docs Fetch",
        error_details="HttpError 404: Document not found",
        run_time="2026-10-12 12:00:00",
    )

    assert "Google Docs Fetch" in html
    assert "Document not found" in html
    assert "Google Docs Fetch" in text
    assert "Document not found" in text


def test_send_email_dry_run(capsys):
    """Test that dry_run=True prints to stdout and never calls SMTP."""
    cfg = SMTPConfig(user="sender@test.com", notification_email="recipient@test.com")
    emailer = Emailer(config=cfg)

    success = emailer.send_email(
        subject="[Test] Sync Report",
        html_content="<p>Test Content</p>",
        text_content="Test Content",
        dry_run=True,
    )

    assert success is True
    captured = capsys.readouterr().out
    assert "[DRY RUN] EMAIL PREVIEW" in captured
    assert "Subject: [Test] Sync Report" in captured
    assert "Test Content" in captured


def test_send_email_mock_client():
    """Test delivering an email using an injected mock SMTP client."""
    cfg = SMTPConfig(user="sender@test.com", notification_email="recipient@test.com")
    emailer = Emailer(config=cfg)

    mock_smtp = MagicMock()
    success = emailer.send_email(
        subject="[Test] Project Update",
        html_content="<p>Hello HTML</p>",
        text_content="Hello Text",
        dry_run=False,
        smtp_client=mock_smtp,
    )

    assert success is True
    mock_smtp.send_message.assert_called_once()
    sent_msg = mock_smtp.send_message.call_args[0][0]
    assert sent_msg["Subject"] == "[Test] Project Update"
    assert sent_msg["To"] == "recipient@test.com"
    assert sent_msg["From"] == "sender@test.com"


@patch("smtplib.SMTP")
def test_send_email_live_smtp_flow(mock_smtp_class):
    """Test full SMTP lifecycle: connect, ehlo, starttls, login, send_message."""
    mock_server = MagicMock()
    mock_smtp_class.return_value.__enter__.return_value = mock_server

    cfg = SMTPConfig(
        host="smtp.gmail.com",
        port=587,
        user="testuser@gmail.com",
        password="app_password_123",
        notification_email="receiver@gmail.com",
    )
    emailer = Emailer(config=cfg)

    success = emailer.send_email(
        subject="[Resume Buddy] New Projects",
        html_content="<h1>Hello</h1>",
        text_content="Hello",
        dry_run=False,
    )

    assert success is True
    mock_smtp_class.assert_called_once_with("smtp.gmail.com", 587, timeout=20.0)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("testuser@gmail.com", "app_password_123")
    mock_server.send_message.assert_called_once()


@patch("smtplib.SMTP")
def test_send_email_handles_auth_error(mock_smtp_class):
    """Test that SMTPAuthenticationError raises EmailAuthError."""
    mock_server = MagicMock()
    mock_server.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Authentication failed")
    mock_smtp_class.return_value.__enter__.return_value = mock_server

    cfg = SMTPConfig(
        user="bad_user@gmail.com",
        password="bad_password",
        notification_email="receiver@gmail.com",
    )
    emailer = Emailer(config=cfg)

    with pytest.raises(EmailAuthError, match="SMTP authentication failed"):
        emailer.send_email(
            subject="Alert",
            html_content="<h1>Err</h1>",
            text_content="Err",
            dry_run=False,
        )


def test_missing_recipient_raises_value_error():
    """Test that sending without recipient raises ValueError."""
    cfg = SMTPConfig(notification_email="")
    emailer = Emailer(config=cfg)

    with pytest.raises(ValueError, match="notification_email must be provided"):
        emailer.send_email(subject="Test", html_content="A", text_content="B")
