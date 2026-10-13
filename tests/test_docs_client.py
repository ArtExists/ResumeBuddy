"""Unit tests for Google Docs client and resume text extraction."""

from unittest.mock import MagicMock
import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response

from resume_buddy.config import GoogleDocsConfig
from resume_buddy.docs_client import (
    GoogleDocsClient,
    GoogleDocsError,
    GoogleDocsNotFoundError,
    GoogleDocsAuthError,
    ResumeDocument,
)


@pytest.fixture
def sample_google_doc_response():
    """Mock Google Docs API response simulating a real resume document."""
    return {
        "documentId": "test_doc_12345",
        "title": "Alex Developer - Resume",
        "body": {
            "content": [
                {
                    "startIndex": 1,
                    "endIndex": 25,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "TITLE"},
                        "elements": [{"textRun": {"content": "Alex Developer\n"}}]
                    }
                },
                {
                    "startIndex": 26,
                    "endIndex": 40,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "HEADING_1"},
                        "elements": [{"textRun": {"content": "Skills\n"}}]
                    }
                },
                {
                    "startIndex": 41,
                    "endIndex": 120,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [
                            {"textRun": {"content": "Languages: Python, Go, TypeScript\n"}},
                            {"textRun": {"content": "Cloud & Tools: Docker, Kubernetes, AWS, PostgreSQL\n"}}
                        ]
                    }
                },
                {
                    "startIndex": 121,
                    "endIndex": 140,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "HEADING_1"},
                        "elements": [{"textRun": {"content": "Projects\n"}}]
                    }
                },
                {
                    "startIndex": 141,
                    "endIndex": 250,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [
                            {"textRun": {"content": "• Distributed Cache: High-performance in-memory LRU cache with raft consensus.\n"}},
                            {"textRun": {"content": "• CLI Tool: Automated devops linter for multi-cloud deployments.\n"}}
                        ]
                    }
                }
            ]
        }
    }


def test_parse_document_with_headings(sample_google_doc_response):
    """Test parsing raw Google Docs JSON into structured sections."""
    client = GoogleDocsClient()
    parsed = client.parse_document(sample_google_doc_response)

    assert isinstance(parsed, ResumeDocument)
    assert parsed.document_id == "test_doc_12345"
    assert parsed.title == "Alex Developer - Resume"

    # Verify section extraction
    skills = parsed.get_section("Skills")
    assert "Python, Go, TypeScript" in skills
    assert "Docker, Kubernetes" in skills

    projects = parsed.get_section("Projects")
    assert "Distributed Cache" in projects
    assert "CLI Tool" in projects

    # Full text verification
    assert "Alex Developer" in parsed.full_text
    assert "Distributed Cache" in parsed.full_text


def test_custom_heading_names():
    """Test parsing with configurable custom heading names."""
    doc_json = {
        "documentId": "doc_custom_headings",
        "title": "Custom Resume",
        "body": {
            "content": [
                {
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [{"textRun": {"content": "Technical Expertise\n"}}]
                    }
                },
                {
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [{"textRun": {"content": "Rust, Tokio, WebAssembly\n"}}]
                    }
                },
                {
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [{"textRun": {"content": "Key Open Source Projects\n"}}]
                    }
                },
                {
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [{"textRun": {"content": "• Async Engine: Blazing fast parser\n"}}]
                    }
                }
            ]
        }
    }

    cfg = GoogleDocsConfig(
        projects_heading="Key Open Source Projects",
        skills_heading="Technical Expertise",
    )
    client = GoogleDocsClient(config=cfg)
    parsed = client.parse_document(doc_json)

    assert "Rust, Tokio" in parsed.get_section("Technical Expertise")
    assert "Async Engine" in parsed.get_section("Key Open Source Projects")


def test_fetch_resume_success_mocked_service(sample_google_doc_response):
    """Test fetch_resume executing call on injected mock service."""
    mock_service = MagicMock()
    mock_get = MagicMock()
    mock_get.execute.return_value = sample_google_doc_response
    mock_service.documents().get.return_value = mock_get

    cfg = GoogleDocsConfig(doc_id="mock_doc_id_999")
    client = GoogleDocsClient(config=cfg, service=mock_service)

    doc = client.fetch_resume()
    assert doc.document_id == "test_doc_12345"
    assert "Distributed Cache" in doc.get_section("Projects")
    mock_service.documents().get.assert_called_once_with(documentId="mock_doc_id_999")


def test_fetch_resume_retry_and_recovery(sample_google_doc_response):
    """Test that transient failures trigger retry with backoff and succeed."""
    mock_service = MagicMock()
    mock_get = MagicMock()
    # First call fails with transient error, second call succeeds
    mock_get.execute.side_effect = [
        ConnectionResetError("Transient network failure"),
        sample_google_doc_response,
    ]
    mock_service.documents().get.return_value = mock_get

    cfg = GoogleDocsConfig(doc_id="test_doc_retry")
    client = GoogleDocsClient(config=cfg, service=mock_service, max_retries=2, backoff_factor=0.01)

    doc = client.fetch_resume()
    assert doc.document_id == "test_doc_12345"
    assert mock_get.execute.call_count == 2


def test_fetch_resume_raises_not_found_on_404():
    """Test that a 404 response raises GoogleDocsNotFoundError."""
    mock_service = MagicMock()
    mock_get = MagicMock()
    
    resp = Response({"status": "404"})
    http_error = HttpError(resp=resp, content=b"Document not found")
    mock_get.execute.side_effect = http_error
    mock_service.documents().get.return_value = mock_get

    cfg = GoogleDocsConfig(doc_id="missing_doc_id")
    client = GoogleDocsClient(config=cfg, service=mock_service)

    with pytest.raises(GoogleDocsNotFoundError):
        client.fetch_resume()


def test_fetch_resume_raises_auth_error_on_403():
    """Test that a 403 response raises GoogleDocsAuthError."""
    mock_service = MagicMock()
    mock_get = MagicMock()

    resp = Response({"status": "403"})
    http_error = HttpError(resp=resp, content=b"Permission denied")
    mock_get.execute.side_effect = http_error
    mock_service.documents().get.return_value = mock_get

    cfg = GoogleDocsConfig(doc_id="forbidden_doc_id")
    client = GoogleDocsClient(config=cfg, service=mock_service)

    with pytest.raises(GoogleDocsAuthError):
        client.fetch_resume()


def test_missing_doc_id_raises_value_error():
    """Test calling fetch_resume without doc_id raises ValueError."""
    client = GoogleDocsClient(config=GoogleDocsConfig(doc_id=""))
    with pytest.raises(ValueError, match="Google Doc ID must be provided"):
        client.fetch_resume()
