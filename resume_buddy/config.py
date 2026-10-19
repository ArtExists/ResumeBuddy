"""Configuration loader combining YAML file settings and .env environment variables."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

# Base directory for the repository root
BASE_DIR = Path(__file__).resolve().parent.parent


def mask_secret(value: Optional[str], visible_chars: int = 4) -> str:
    """Mask sensitive string values for safe logging."""
    if not value:
        return "<unset>"
    if len(value) <= visible_chars * 2:
        return "********"
    return f"{value[:visible_chars]}...{value[-visible_chars:]}"


class AppConfig(BaseModel):
    name: str = "Resume Buddy"
    target_field: str = "Full-Stack Software Engineering"
    state_db_path: str = "resume_buddy.db"
    send_error_notifications: bool = True


class GoogleDocsConfig(BaseModel):
    doc_id: str = ""
    service_account_file: str = "credentials.json"
    service_account_json_content: Optional[str] = None
    projects_heading: str = "Projects"
    skills_heading: str = "Skills"


class GitHubConfig(BaseModel):
    username: str = ""
    token: str = ""
    skip_forks: bool = True
    skip_archived: bool = True
    max_repos_to_scan: int = 50


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    provider: str = "gemini"
    model: str = "gemini-3.8-flash"
    api_key: str = ""
    max_retries: int = 2
    retry_delay_seconds: float = 2.0
    mistral_api_key: str = ""
    mistral_model: str = "mistral-small-latest"
    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemini-2.0-flash-exp:free"
    fallback_provider: Optional[str] = "mistral"


class SMTPConfig(BaseModel):
    host: str = "smtp.gmail.com"
    port: int = 587
    user: str = ""
    password: str = ""
    notification_email: str = ""
    subject_prefix: str = "[Resume Buddy]"


class Config(BaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    google_docs: GoogleDocsConfig = Field(default_factory=GoogleDocsConfig)
    github: GitHubConfig = Field(default_factory=GitHubConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    email: SMTPConfig = Field(default_factory=SMTPConfig)

    def validate_for_run(self, dry_run: bool = False, require_google_docs: bool = True) -> list[str]:
        """Validate required configuration settings.
        
        Returns a list of missing configuration key names.
        """
        missing: list[str] = []

        if not self.github.username:
            missing.append("GITHUB_USERNAME")
        if not self.github.token:
            missing.append("GITHUB_TOKEN")

        if require_google_docs:
            if not self.google_docs.doc_id:
                missing.append("GOOGLE_DOC_ID")
            
            # Check service account credentials
            has_file = bool(self.google_docs.service_account_file and Path(self.google_docs.service_account_file).exists())
            has_content = bool(self.google_docs.service_account_json_content)
            if not (has_file or has_content):
                missing.append("GOOGLE_SERVICE_ACCOUNT_JSON (file or inline content)")

        if not self.llm.api_key and not self.llm.mistral_api_key:
            missing.append("GEMINI_API_KEY (or MISTRAL_API_KEY)")

        if not dry_run:
            if not self.email.user:
                missing.append("SMTP_USER")
            if not self.email.password:
                missing.append("SMTP_PASSWORD")
            if not self.email.notification_email:
                missing.append("NOTIFICATION_EMAIL")

        return missing

    def safe_summary(self) -> dict[str, Any]:
        """Return a sanitized dictionary representation with secrets masked."""
        return {
            "app": {
                "name": self.app.name,
                "target_field": self.app.target_field,
                "state_db_path": self.app.state_db_path,
                "send_error_notifications": self.app.send_error_notifications,
            },
            "google_docs": {
                "doc_id": mask_secret(self.google_docs.doc_id, 4),
                "service_account_file": self.google_docs.service_account_file,
                "has_inline_credentials": bool(self.google_docs.service_account_json_content),
                "projects_heading": self.google_docs.projects_heading,
                "skills_heading": self.google_docs.skills_heading,
            },
            "github": {
                "username": self.github.username or "<unset>",
                "token": mask_secret(self.github.token, 4),
                "skip_forks": self.github.skip_forks,
                "skip_archived": self.github.skip_archived,
                "max_repos_to_scan": self.github.max_repos_to_scan,
            },
            "llm": {
                "provider": self.llm.provider,
                "model": self.llm.model,
                "api_key": mask_secret(self.llm.api_key, 4),
                "mistral_api_key": mask_secret(self.llm.mistral_api_key, 4),
                "mistral_model": self.llm.mistral_model,
                "fallback_provider": self.llm.fallback_provider,
                "max_retries": self.llm.max_retries,
                "retry_delay_seconds": self.llm.retry_delay_seconds,
            },
            "email": {
                "host": self.email.host,
                "port": self.email.port,
                "user": self.email.user or "<unset>",
                "password": mask_secret(self.email.password, 2),
                "notification_email": self.email.notification_email or "<unset>",
                "subject_prefix": self.email.subject_prefix,
            },
        }


def load_config(
    config_yaml_path: Optional[str | Path] = None,
    env_path: Optional[str | Path] = None,
) -> Config:
    """Load configuration from config.yaml and environment variables (.env).
    
    Environment variables always override values from config.yaml.
    """
    # 1. Load .env if present
    if env_path is not None:
        load_dotenv(Path(env_path), override=True)
    else:
        env_default = BASE_DIR / ".env"
        if env_default.exists():
            load_dotenv(env_default, override=True)
        else:
            load_dotenv(override=False)

    # 2. Load YAML config
    yaml_data: dict[str, Any] = {}
    resolved_yaml_path = Path(config_yaml_path) if config_yaml_path else (BASE_DIR / "config.yaml")
    if resolved_yaml_path.exists():
        with open(resolved_yaml_path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f)
            if isinstance(loaded, dict):
                yaml_data = loaded

    # 3. Construct structured sections with YAML defaults and env overrides
    app_data = yaml_data.get("app", {})
    app_cfg = AppConfig(
        name=os.getenv("APP_NAME", app_data.get("name", "Resume Buddy")),
        target_field=os.getenv("TARGET_FIELD", app_data.get("target_field", "Full-Stack Software Engineering")),
        state_db_path=os.getenv("STATE_DB_PATH", app_data.get("state_db_path", "resume_buddy.db")),
        send_error_notifications=bool(
            os.getenv(
                "SEND_ERROR_NOTIFICATIONS",
                str(app_data.get("send_error_notifications", True)),
            ).lower() in ("true", "1", "yes")
        ),
    )

    docs_data = yaml_data.get("google_docs", {})
    headings_data = docs_data.get("headings", {})
    docs_cfg = GoogleDocsConfig(
        doc_id=os.getenv("GOOGLE_DOC_ID", docs_data.get("doc_id", "")),
        service_account_file=os.getenv(
            "GOOGLE_SERVICE_ACCOUNT_JSON",
            docs_data.get("service_account_file", "credentials.json"),
        ),
        service_account_json_content=os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT"),
        projects_heading=os.getenv(
            "GOOGLE_DOCS_PROJECTS_HEADING",
            headings_data.get("projects", "Projects"),
        ),
        skills_heading=os.getenv(
            "GOOGLE_DOCS_SKILLS_HEADING",
            headings_data.get("skills", "Skills"),
        ),
    )

    gh_data = yaml_data.get("github", {})
    gh_cfg = GitHubConfig(
        username=os.getenv("GITHUB_USERNAME", gh_data.get("username", "")),
        token=os.getenv("GITHUB_TOKEN", gh_data.get("token", "")),
        skip_forks=bool(
            os.getenv(
                "GITHUB_SKIP_FORKS",
                str(gh_data.get("skip_forks", True)),
            ).lower() in ("true", "1", "yes")
        ),
        skip_archived=bool(
            os.getenv(
                "GITHUB_SKIP_ARCHIVED",
                str(gh_data.get("skip_archived", True)),
            ).lower() in ("true", "1", "yes")
        ),
        max_repos_to_scan=int(
            os.getenv("GITHUB_MAX_REPOS", str(gh_data.get("max_repos_to_scan", 50)))
        ),
    )

    llm_data = yaml_data.get("llm", {})
    llm_cfg = LLMConfig(
        provider=os.getenv("LLM_PROVIDER", llm_data.get("provider", "gemini")),
        model=os.getenv("LLM_MODEL", llm_data.get("model", "gemini-3.8-flash")),
        api_key=os.getenv("GEMINI_API_KEY", os.getenv("LLM_API_KEY", llm_data.get("api_key", ""))),
        mistral_api_key=os.getenv("MISTRAL_API_KEY", llm_data.get("mistral_api_key", "")),
        mistral_model=os.getenv("MISTRAL_MODEL", llm_data.get("mistral_model", "mistral-small-latest")),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", llm_data.get("openrouter_api_key", "")),
        openrouter_model=os.getenv("OPENROUTER_MODEL", llm_data.get("openrouter_model", "google/gemini-2.0-flash-exp:free")),
        fallback_provider=os.getenv("LLM_FALLBACK_PROVIDER", llm_data.get("fallback_provider", "mistral")),
        max_retries=int(os.getenv("LLM_MAX_RETRIES", str(llm_data.get("max_retries", 2)))),
        retry_delay_seconds=float(
            os.getenv("LLM_RETRY_DELAY", str(llm_data.get("retry_delay_seconds", 2.0)))
        ),
    )

    email_data = yaml_data.get("email", {})
    email_cfg = SMTPConfig(
        host=os.getenv("SMTP_HOST", email_data.get("host", "smtp.gmail.com")),
        port=int(os.getenv("SMTP_PORT", str(email_data.get("port", 587)))),
        user=os.getenv("SMTP_USER", email_data.get("user", "")),
        password=os.getenv("SMTP_PASSWORD", email_data.get("password", "")),
        notification_email=os.getenv(
            "NOTIFICATION_EMAIL",
            email_data.get("notification_email", ""),
        ),
        subject_prefix=os.getenv(
            "EMAIL_SUBJECT_PREFIX",
            email_data.get("subject_prefix", "[Resume Buddy]"),
        ),
    )

    return Config(
        app=app_cfg,
        google_docs=docs_cfg,
        github=gh_cfg,
        llm=llm_cfg,
        email=email_cfg,
    )
