"""Resume parser for uploaded files (PDF, DOCX, TXT).

Extracts raw text and identifies standard sections from uploaded documents
without requiring external API credentials.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Optional

from resume_buddy.docs_client import ResumeDocument

# Common resume section headers to look for
STANDARD_HEADINGS = [
    "experience",
    "work experience",
    "professional experience",
    "employment history",
    "projects",
    "technical projects",
    "personal projects",
    "skills",
    "technical skills",
    "core competencies",
    "education",
    "certifications",
    "licenses & certifications",
    "summary",
    "professional summary",
    "objective",
    "awards",
    "publications",
]


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract plain text from PDF bytes using pypdf."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ImportError(
            "The 'pypdf' package is required to parse PDF resumes. "
            "Please install it using: pip install pypdf"
        ) from exc

    reader = PdfReader(io.BytesIO(file_bytes))
    page_texts: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            page_texts.append(text)
    return "\n\n".join(page_texts).strip()


def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract plain text from DOCX bytes including paragraphs and tables."""
    try:
        import docx
    except ImportError as exc:
        raise ImportError(
            "The 'python-docx' package is required to parse DOCX resumes. "
            "Please install it using: pip install python-docx"
        ) from exc

    doc = docx.Document(io.BytesIO(file_bytes))
    elements: list[str] = []

    for paragraph in doc.paragraphs:
        txt = paragraph.text.strip()
        if txt:
            elements.append(txt)

    for table in doc.tables:
        for row in table.rows:
            row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_cells:
                elements.append(" | ".join(row_cells))

    return "\n".join(elements).strip()


def extract_text_from_plain(file_bytes: bytes) -> str:
    """Decode plain text bytes with fallback encoding."""
    try:
        return file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1", errors="replace")


def parse_sections(raw_text: str) -> dict[str, str]:
    """Parse resume text into sections based on recognized headings."""
    lines = raw_text.splitlines()
    sections: dict[str, list[str]] = {"intro": []}
    current_section = "intro"

    heading_lookup = {h.lower(): h.title() for h in STANDARD_HEADINGS}

    for line in lines:
        cleaned = line.strip()
        if not cleaned:
            continue

        normalized = re.sub(r"[:\-_#*]", "", cleaned).strip().lower()

        # Check if line matches a known heading (standalone line, under 45 chars)
        matched_heading = None
        if len(cleaned) <= 45:
            for key, display_name in heading_lookup.items():
                if normalized == key or normalized == f"{key}s":
                    matched_heading = display_name
                    break

        if matched_heading:
            current_section = matched_heading
            if current_section not in sections:
                sections[current_section] = []
        else:
            sections[current_section].append(cleaned)

    return {
        sec: "\n".join(content).strip()
        for sec, content in sections.items()
        if content
    }


def parse_resume_file(
    file_bytes: bytes,
    filename: str,
) -> ResumeDocument:
    """Parse an uploaded resume file (PDF, DOCX, TXT) into a ResumeDocument.

    Raises:
        ValueError: If the file type is unsupported or content is empty.
    """
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        raw_text = extract_text_from_pdf(file_bytes)
    elif ext == ".docx":
        raw_text = extract_text_from_docx(file_bytes)
    elif ext in (".txt", ".md"):
        raw_text = extract_text_from_plain(file_bytes)
    elif ext == ".doc":
        raise ValueError(
            "Legacy .doc format is not supported directly. "
            "Please convert or save the file as .docx or .pdf before uploading."
        )
    else:
        raise ValueError(
            f"Unsupported file format '{ext}'. Please upload a PDF (.pdf) or Word (.docx) document."
        )

    if not raw_text.strip():
        raise ValueError(
            f"Could not extract any text from '{filename}'. "
            "Ensure the file contains selectable text rather than a scanned image."
        )

    sections = parse_sections(raw_text)
    doc_title = Path(filename).stem

    return ResumeDocument(
        document_id=filename,
        title=doc_title,
        full_text=raw_text,
        sections=sections,
    )
