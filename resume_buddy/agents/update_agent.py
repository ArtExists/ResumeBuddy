"""LLM agent for drafting resume bullet points and identifying new skills from new GitHub repos."""

from __future__ import annotations

import json
import logging
import re
from typing import Sequence
from pydantic import BaseModel, Field, ValidationError

from resume_buddy.agents.llm import LLMParseError, LLMProvider
from resume_buddy.github_client import Repository

logger = logging.getLogger(__name__)


class ProjectBullet(BaseModel):
    """Resume bullet points and tech stack for a specific GitHub project."""
    project_name: str
    repo_url: str = ""
    bullets: list[str] = Field(
        ...,
        description="2-3 impact-driven bullet points starting with strong action verbs",
    )
    technologies_used: list[str] = Field(
        default_factory=list,
        description="Technologies, frameworks, or tools used in this project",
    )


class ResumeUpdateOutput(BaseModel):
    """Strict JSON schema returned by the Resume Update Agent."""
    projects: list[ProjectBullet] = Field(
        default_factory=list,
        description="Drafted bullet points for each newly discovered project",
    )
    new_skills: list[str] = Field(
        default_factory=list,
        description="New skills demonstrated in these projects not already on the resume",
    )


def extract_json_block(text: str) -> str:
    """Extract raw JSON string from LLM response, stripping markdown code blocks if present."""
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        return match.group(1).strip()
    return text


class ResumeUpdateAgent:
    """Agent that analyzes newly added GitHub repos and drafts resume updates."""

    SYSTEM_INSTRUCTION = (
        "You are an expert technical resume writer.\n"
        "Your task is to analyze newly created GitHub repositories and draft additions for a software engineer's resume.\n\n"
        "STRICT CONSTRAINTS:\n"
        "1. You are strictly ADDITIVE. You must ONLY draft new bullet points and new skills to insert.\n"
        "2. Do NOT rewrite, alter, or remove existing resume content.\n"
        "3. For each project, write 2 to 3 concise, high-impact bullet points following the Google XYZ formula: "
        "'Accomplished [X] as measured by [Y], by doing [Z]'. Start each bullet with a strong action verb.\n"
        "4. In 'new_skills', identify technical skills, tools, or libraries demonstrated in the new projects "
        "that are NOT already present in the existing resume.\n"
        "5. Output must be valid JSON conforming strictly to the required schema."
    )

    def __init__(self, llm_provider: LLMProvider) -> None:
        self.llm_provider = llm_provider

    def _build_prompt(
        self,
        resume_text: str,
        new_repos: Sequence[Repository],
    ) -> str:
        """Construct the prompt containing resume context and new repo details."""
        repo_blocks = []
        for repo in new_repos:
            languages_str = ", ".join(repo.languages.keys()) if repo.languages else "Not detected"
            readme_excerpt = (repo.readme or "").strip()[:800]
            if readme_excerpt:
                readme_excerpt = f"\n  README excerpt:\n    {readme_excerpt}"

            repo_blocks.append(
                f"- Project: {repo.name}\n"
                f"  URL: {repo.html_url}\n"
                f"  Description: {repo.description or 'No description provided'}\n"
                f"  Languages: {languages_str}"
                f"{readme_excerpt}"
            )

        repos_content = "\n\n".join(repo_blocks)

        schema_json = json.dumps(ResumeUpdateOutput.model_json_schema(), indent=2)

        return (
            f"=== EXISTING RESUME CONTENT ===\n"
            f"{resume_text.strip() or 'No prior resume content provided.'}\n\n"
            f"=== NEW GITHUB REPOSITORIES TO ADD ===\n"
            f"{repos_content}\n\n"
            f"=== JSON SCHEMA ===\n"
            f"Return a single JSON object adhering to this schema:\n"
            f"{schema_json}\n\n"
            f"Return ONLY valid JSON."
        )

    def generate_update(
        self,
        resume_text: str,
        new_repos: Sequence[Repository],
    ) -> ResumeUpdateOutput:
        """Generate structured resume updates with validation and a 1-retry fallback."""
        if not new_repos:
            return ResumeUpdateOutput(projects=[], new_skills=[])

        prompt = self._build_prompt(resume_text, new_repos)

        # Attempt 1
        raw_response = self.llm_provider.generate(
            prompt=prompt,
            system_instruction=self.SYSTEM_INSTRUCTION,
            json_mode=True,
        )

        first_err_msg = ""
        try:
            return self._parse_and_validate(raw_response)
        except (json.JSONDecodeError, ValidationError) as exc:
            first_err_msg = str(exc)
            logger.warning(
                "Initial ResumeUpdateAgent output failed validation: %s. Retrying once with corrective prompt...",
                first_err_msg,
            )

        # Retry once on parse/validation failure with explicit corrective prompt
        corrective_prompt = (
            f"{prompt}\n\n"
            f"CORRECTION REQUIRED:\n"
            f"Your previous output was invalid and caused this error: {first_err_msg}\n"
            f"Invalid output snippet: {raw_response[:300]}\n"
            f"Please output strictly valid JSON conforming to the schema."
        )

        retry_response = self.llm_provider.generate(
            prompt=corrective_prompt,
            system_instruction=self.SYSTEM_INSTRUCTION,
            json_mode=True,
        )

        try:
            return self._parse_and_validate(retry_response)
        except (json.JSONDecodeError, ValidationError) as second_err:
            logger.error("ResumeUpdateAgent failed after retry: %s", second_err)
            raise LLMParseError(
                f"ResumeUpdateAgent output failed validation after retry: {second_err}"
            ) from second_err

    def _parse_and_validate(self, raw_text: str) -> ResumeUpdateOutput:
        """Parse text to JSON and validate against Pydantic model."""
        cleaned_json = extract_json_block(raw_text)
        data = json.loads(cleaned_json)
        return ResumeUpdateOutput.model_validate(data)
