"""Unit tests for configuration loading, overrides, validation, and secret masking."""

from pathlib import Path
import pytest
from resume_buddy.config import load_config, mask_secret, Config


def test_default_config_loading(sample_config_yaml: Path):
    """Test loading configuration from a YAML file without environment overrides."""
    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    
    assert cfg.app.name == "Test Resume Buddy"
    assert cfg.app.target_field == "Cloud Systems"
    assert cfg.google_docs.projects_heading == "Selected Projects"
    assert cfg.google_docs.skills_heading == "Technical Skills"
    assert cfg.github.skip_forks is False
    assert cfg.github.skip_archived is True
    assert cfg.github.max_repos_to_scan == 10
    assert cfg.llm.provider == "fake"
    assert cfg.email.subject_prefix == "[Test]"


def test_env_overrides(sample_config_yaml: Path, monkeypatch: pytest.MonkeyPatch):
    """Test that environment variables take precedence over config.yaml values."""
    monkeypatch.setenv("GITHUB_USERNAME", "testuser")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secrettoken12345")
    monkeypatch.setenv("GOOGLE_DOC_ID", "doc_abc123")
    monkeypatch.setenv("TARGET_FIELD", "AI Research")
    monkeypatch.setenv("SMTP_PORT", "465")
    monkeypatch.setenv("GITHUB_SKIP_FORKS", "true")

    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")

    assert cfg.github.username == "testuser"
    assert cfg.github.token == "ghp_secrettoken12345"
    assert cfg.google_docs.doc_id == "doc_abc123"
    assert cfg.app.target_field == "AI Research"
    assert cfg.email.port == 465
    assert cfg.github.skip_forks is True


def test_validation_detects_missing_keys(sample_config_yaml: Path):
    """Test that validate_for_run correctly lists missing required keys."""
    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    
    missing = cfg.validate_for_run(dry_run=False)
    assert "GITHUB_USERNAME" in missing
    assert "GITHUB_TOKEN" in missing
    assert "GOOGLE_DOC_ID" in missing
    assert any("GEMINI_API_KEY" in item for item in missing)
    assert "SMTP_USER" in missing
    assert "SMTP_PASSWORD" in missing
    assert "NOTIFICATION_EMAIL" in missing


def test_validation_satisfied_by_mistral_key(sample_config_yaml: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Test that MISTRAL_API_KEY satisfies LLM validation when GEMINI_API_KEY is not set."""
    creds_file = tmp_path / "mock_creds.json"
    creds_file.write_text("{}", encoding="utf-8")

    monkeypatch.setenv("GITHUB_USERNAME", "alice")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock")
    monkeypatch.setenv("GOOGLE_DOC_ID", "doc_123")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", str(creds_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral_key_mock")

    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    missing_dry = cfg.validate_for_run(dry_run=True)
    assert missing_dry == []


def test_validation_dry_run_exemption(sample_config_yaml: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Test that dry_run mode does not require SMTP credentials."""
    creds_file = tmp_path / "mock_creds.json"
    creds_file.write_text("{}", encoding="utf-8")

    monkeypatch.setenv("GITHUB_USERNAME", "alice")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock")
    monkeypatch.setenv("GOOGLE_DOC_ID", "doc_123")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", str(creds_file))
    monkeypatch.setenv("GEMINI_API_KEY", "ai_key_mock")

    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    
    missing_dry = cfg.validate_for_run(dry_run=True)
    assert missing_dry == []

    missing_live = cfg.validate_for_run(dry_run=False)
    assert "SMTP_USER" in missing_live
    assert "SMTP_PASSWORD" in missing_live
    assert "NOTIFICATION_EMAIL" in missing_live


def test_inline_service_account_content(sample_config_yaml: Path, monkeypatch: pytest.MonkeyPatch):
    """Test that GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT satisfies credentials without a file."""
    monkeypatch.setenv("GITHUB_USERNAME", "alice")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock")
    monkeypatch.setenv("GOOGLE_DOC_ID", "doc_123")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT", '{"type": "service_account"}')
    monkeypatch.setenv("GEMINI_API_KEY", "ai_key_mock")

    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    
    missing = cfg.validate_for_run(dry_run=True)
    assert missing == []
    assert cfg.safe_summary()["google_docs"]["has_inline_credentials"] is True


def test_mask_secret():
    """Test masking secrets for safe logs."""
    assert mask_secret("") == "<unset>"
    assert mask_secret(None) == "<unset>"
    assert mask_secret("short") == "********"
    assert mask_secret("ghp_1234567890abcdef") == "ghp_...cdef"


def test_safe_summary_does_not_leak_secrets(sample_config_yaml: Path, monkeypatch: pytest.MonkeyPatch):
    """Test that safe_summary masks all sensitive credentials."""
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_SuperSecretGitHubToken999")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySuperSecretGeminiKey123")
    monkeypatch.setenv("SMTP_PASSWORD", "SuperSecretAppPassword456")

    cfg = load_config(config_yaml_path=sample_config_yaml, env_path=sample_config_yaml.parent / "non_existent.env")
    summary = cfg.safe_summary()

    # Verify original secrets are never in the summary representation
    summary_str = str(summary)
    assert "ghp_SuperSecretGitHubToken999" not in summary_str
    assert "AIzaSySuperSecretGeminiKey123" not in summary_str
    assert "SuperSecretAppPassword456" not in summary_str

    # Verify masked representations
    assert summary["github"]["token"] == "ghp_...n999"
    assert summary["llm"]["api_key"] == "AIza...y123"
