"""Google Docs client for fetching and parsing resume text using Service Account credentials."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

from google.oauth2 import service_account
from googleapiclient.discovery import Resource, build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

from resume_buddy.config import GoogleDocsConfig

logger = logging.getLogger(__name__)

DOCS_SCOPES = [
    "https://www.googleapis.com/auth/documents.readonly",
]


class GoogleDocsError(Exception):
    """Base exception for Google Docs operations."""
    pass


class GoogleDocsAuthError(GoogleDocsError):
    """Exception raised when service account authentication fails."""
    pass


class GoogleDocsNotFoundError(GoogleDocsError):
    """Exception raised when document is not found or inaccessible."""
    pass


class ResumeDocument(BaseModel):
    """Structured representation of a parsed resume from Google Docs."""
    document_id: str
    title: str = ""
    full_text: str = ""
    sections: dict[str, str] = Field(default_factory=dict)

    def get_section(self, heading_name: str) -> str:
        """Retrieve section text by case-insensitive heading name."""
        target = heading_name.strip().lower()
        for sec_name, content in self.sections.items():
            if sec_name.strip().lower() == target:
                return content
        return ""


def extract_paragraph_text(paragraph: dict[str, Any]) -> str:
    """Extract plain text from paragraph elements."""
    text_pieces = []
    for elem in paragraph.get("elements", []):
        text_run = elem.get("textRun")
        if text_run and "content" in text_run:
            text_pieces.append(text_run["content"])
    return "".join(text_pieces)


def is_heading_paragraph(paragraph: dict[str, Any], known_headings: list[str]) -> tuple[bool, str]:
    """Determine whether a paragraph represents a section heading.
    
    Checks both namedStyleType (HEADING_1, HEADING_2, etc.) and direct text matches
    against known heading names (e.g. 'Projects', 'Skills').
    """
    style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "")
    text = extract_paragraph_text(paragraph).strip()

    if not text:
        return False, ""

    # Check if style is an explicit heading
    if style in ("HEADING_1", "HEADING_2", "HEADING_3", "TITLE"):
        return True, text

    # Check if text directly matches one of the known headings
    for known in known_headings:
        if text.lower() == known.strip().lower():
            return True, text

    return False, ""


class GoogleDocsClient:
    """Client for retrieving and parsing resume documents from Google Docs."""

    def __init__(
        self,
        config: Optional[GoogleDocsConfig] = None,
        service: Optional[Resource] = None,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
    ) -> None:
        self.config = config or GoogleDocsConfig()
        self._service = service
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

    def _get_service(self) -> Resource:
        """Initialize Google Docs API service via Service Account credentials."""
        if self._service is not None:
            return self._service

        creds = self._load_credentials()
        try:
            self._service = build("docs", "v1", credentials=creds, cache_discovery=False)
            return self._service
        except Exception as e:
            logger.error("Failed to build Google Docs service: %s", e)
            raise GoogleDocsError(f"Could not build Google Docs API service: {e}") from e

    def _load_credentials(self) -> service_account.Credentials:
        """Load service account credentials from inline content or file."""
        try:
            if self.config.service_account_json_content:
                info = json.loads(self.config.service_account_json_content)
                return service_account.Credentials.from_service_account_info(
                    info, scopes=DOCS_SCOPES
                )

            file_path = Path(self.config.service_account_file)
            if not file_path.exists():
                raise GoogleDocsAuthError(
                    f"Service account file not found at: {file_path.resolve()}"
                )

            return service_account.Credentials.from_service_account_file(
                str(file_path), scopes=DOCS_SCOPES
            )
        except json.JSONDecodeError as e:
            raise GoogleDocsAuthError(f"Invalid JSON in service account content: {e}") from e
        except Exception as e:
            raise GoogleDocsAuthError(f"Error loading service account credentials: {e}") from e

    def fetch_resume(self, document_id: Optional[str] = None) -> ResumeDocument:
        """Fetch the Google Doc by ID and parse it into structured sections with retry/backoff."""
        doc_id = document_id or self.config.doc_id
        if not doc_id:
            raise ValueError("Google Doc ID must be provided or configured.")

        service = self._get_service()
        last_exception: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info("Fetching Google Doc %s (attempt %d/%d)...", doc_id[:6] + "...", attempt, self.max_retries)
                response = (
                    service.documents()
                    .get(documentId=doc_id)
                    .execute()
                )
                return self.parse_document(response)
            except HttpError as e:
                status = getattr(e.resp, "status", None)
                if status == 404:
                    raise GoogleDocsNotFoundError(f"Document {doc_id} not found.") from e
                if status in (401, 403):
                    raise GoogleDocsAuthError(f"Permission denied accessing document {doc_id}: {e}") from e
                
                last_exception = e
                logger.warning("Google Docs API HTTP error on attempt %d: %s", attempt, e)
            except Exception as e:
                last_exception = e
                logger.warning("Google Docs fetch failed on attempt %d: %s", attempt, e)

            if attempt < self.max_retries:
                sleep_time = self.backoff_factor ** attempt
                time.sleep(sleep_time)

        raise GoogleDocsError(
            f"Failed to fetch Google Doc after {self.max_retries} attempts: {last_exception}"
        ) from last_exception

    def parse_document(self, doc_data: dict[str, Any]) -> ResumeDocument:
        """Parse raw Google Docs document JSON into a structured ResumeDocument."""
        doc_id = doc_data.get("documentId", "")
        title = doc_data.get("title", "")
        body = doc_data.get("body", {})
        content_items = body.get("content", [])

        full_text_parts: list[str] = []
        sections: dict[str, list[str]] = {}
        current_section = "intro"
        sections[current_section] = []

        known_headings = [
            self.config.projects_heading,
            self.config.skills_heading,
            "Experience",
            "Education",
            "Certifications",
            "Summary",
            "Projects",
            "Skills",
        ]

        for item in content_items:
            paragraph = item.get("paragraph")
            if not paragraph:
                continue

            text = extract_paragraph_text(paragraph)
            if not text:
                continue

            full_text_parts.append(text)

            is_heading, heading_name = is_heading_paragraph(paragraph, known_headings)
            if is_heading:
                current_section = heading_name.strip()
                if current_section not in sections:
                    sections[current_section] = []
            else:
                sections[current_section].append(text)

        # Merge text for each section
        merged_sections: dict[str, str] = {
            sec: "".join(lines).strip()
            for sec, lines in sections.items()
            if "".join(lines).strip()
        }

        return ResumeDocument(
            document_id=doc_id,
            title=title,
            full_text="".join(full_text_parts).strip(),
            sections=merged_sections,
        )
