"""Tests for the uploaded resume parser module."""

import io
from pathlib import Path
import pytest
import docx

from resume_buddy.resume_parser import (
    extract_text_from_docx,
    extract_text_from_plain,
    parse_resume_file,
    parse_sections,
)


def test_parse_plain_text():
    sample_text = """John Doe
Software Engineer | john@example.com

SKILLS
Python, TypeScript, Docker, PostgreSQL, React

EXPERIENCE
Software Engineer at Acme Corp
- Built REST APIs serving 1M requests per day.
- Reduced database latency by 35%.

PROJECTS
ResumeBuddy
- Automated GitHub syncing with Google Docs.

EDUCATION
B.S. in Computer Science, University of Technology
"""
    raw_bytes = sample_text.encode("utf-8")
    doc = parse_resume_file(raw_bytes, "resume.txt")

    assert doc.document_id == "resume.txt"
    assert doc.title == "resume"
    assert "John Doe" in doc.full_text
    assert "Skills" in doc.sections
    assert "Python, TypeScript" in doc.sections["Skills"]
    assert "Experience" in doc.sections
    assert "Built REST APIs" in doc.sections["Experience"]
    assert "Projects" in doc.sections
    assert "Education" in doc.sections


def test_parse_docx_file():
    # Build an in-memory DOCX document
    d = docx.Document()
    d.add_heading("Jane Developer", level=0)
    d.add_heading("Technical Skills", level=1)
    d.add_paragraph("Python, Go, Kubernetes, AWS, GraphQL")
    d.add_heading("Experience", level=1)
    d.add_paragraph("Lead Developer at Example Labs")
    d.add_paragraph("Engineered real-time data streaming pipeline handling 50k events/sec.")

    buf = io.BytesIO()
    d.save(buf)
    docx_bytes = buf.getvalue()

    doc = parse_resume_file(docx_bytes, "Jane_Developer_Resume.docx")
    assert doc.title == "Jane_Developer_Resume"
    assert "Jane Developer" in doc.full_text
    assert "Kubernetes" in doc.full_text
    assert "Technical Skills" in doc.sections or "Skills" in doc.sections


def test_parse_legacy_doc_raises_informative_error():
    with pytest.raises(ValueError, match="Legacy .doc format is not supported directly"):
        parse_resume_file(b"fake binary content", "my_resume.doc")


def test_parse_unsupported_format_raises_error():
    with pytest.raises(ValueError, match="Unsupported file format"):
        parse_resume_file(b"some binary data", "archive.zip")


def test_parse_empty_content_raises_error():
    with pytest.raises(ValueError, match="Could not extract any text"):
        parse_resume_file(b"   \n\t  ", "empty.txt")


def test_parse_sections_grouping():
    text = """Header line
Summary:
Passionate engineer with 5 years experience.
Work Experience:
Senior Developer at Tech Co.
Projects:
Personal Portfolio and Blog.
"""
    sections = parse_sections(text)
    assert "Summary" in sections
    assert "Passionate engineer" in sections["Summary"]
    assert "Work Experience" in sections
    assert "Senior Developer" in sections["Work Experience"]
    assert "Projects" in sections


def test_parse_pdf_file(mocker):
    mock_page1 = mocker.MagicMock()
    mock_page1.extract_text.return_value = "Alex Smith\nSkills\nPython, Docker\nExperience\nSoftware Dev"
    mock_reader = mocker.MagicMock()
    mock_reader.pages = [mock_page1]

    mocker.patch("resume_buddy.resume_parser.PdfReader", return_value=mock_reader)

    doc = parse_resume_file(b"%PDF-1.4...", "alex_resume.pdf")
    assert doc.title == "alex_resume"
    assert "Alex Smith" in doc.full_text
    assert "Skills" in doc.sections

