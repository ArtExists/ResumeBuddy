"""LLM agent for researching current industry trends and suggesting new domains worth exploring."""

from __future__ import annotations

import json
import logging
from typing import Sequence
from pydantic import BaseModel, Field, ValidationError

from resume_buddy.agents.llm import LLMParseError, LLMProvider
from resume_buddy.agents.update_agent import extract_json_block

logger = logging.getLogger(__name__)


class IndustryTrend(BaseModel):
    """A specific emerging or high-demand trend in the user's field."""
    trend_title: str = Field(..., description="Short title of the industry trend")
    description: str = Field(..., description="Explanation of what the trend is and why it matters")
    relevance_to_field: str = Field(..., description="Why this is directly relevant to the user's career")
    key_technologies: list[str] = Field(
        default_factory=list,
        description="Relevant tools, frameworks, or methodologies associated with this trend",
    )


class DomainSuggestion(BaseModel):
    """A high-potential domain or niche recommended for exploration."""
    domain_name: str = Field(..., description="Name of the domain (e.g. Distributed Consensus, Edge AI)")
    why_worth_exploring: str = Field(..., description="Career or technical benefits of exploring this domain")
    suggested_project_ideas: list[str] = Field(
        default_factory=list,
        description="1-2 concrete, resume-worthy project ideas the user could build",
    )
    recommended_learning_resources: list[str] = Field(
        default_factory=list,
        description="Suggested papers, documentation, or frameworks to investigate",
    )


class RecommendedProject(BaseModel):
    """A concrete project recommended for the candidate's portfolio."""
    title: str = Field(..., description="Project name")
    difficulty: str = Field(..., description="'Core' for in-depth resume pieces, or 'Easy' for quick weekend projects")
    estimated_time: str = Field(default="1-2 weeks", description="Estimated build time (e.g. '1-2 days' or '1-2 weeks')")
    description: str = Field(..., description="What the project does and key architectural components")
    why_it_helps_resume: str = Field(..., description="Why recruiters and hiring managers will value this on a resume")
    technologies_to_use: list[str] = Field(
        default_factory=list,
        description="Recommended technologies, libraries, or tools",
    )


class TrendResearchOutput(BaseModel):
    """Strict JSON schema returned by the Trend Agent."""
    field: str = Field(..., description="The user's target career field")
    trends: list[IndustryTrend] = Field(
        default_factory=list,
        description="List of 2-3 current industry trends",
    )
    suggested_domains: list[DomainSuggestion] = Field(
        default_factory=list,
        description="List of 2-3 emerging domains worth exploring",
    )
    recommended_projects: list[RecommendedProject] = Field(
        default_factory=list,
        description="Exactly 3 projects: 2 core portfolio projects and 1 quick/easy project",
    )


class TrendAgent:
    """Agent that researches modern engineering trends and suggests high-growth areas."""

    SYSTEM_INSTRUCTION = (
        "You are an elite engineering career strategist and technology trend researcher.\n"
        "Your task is to analyze modern industry trends in the user's target field, "
        "evaluate their existing skill set, and suggest high-value domains and project ideas worth exploring.\n\n"
        "STRICT CONSTRAINTS:\n"
        "1. Identify 2 to 3 actionable, modern trends currently gaining momentum in the industry.\n"
        "2. Suggest 2 to 3 high-impact domains with exploration rationales.\n"
        "3. In 'recommended_projects', suggest EXACTLY 3 actionable projects:\n"
        "   - Exactly 2 Core projects (difficulty='Core', estimated_time='1-2 weeks'): substantial architecture, deep engineering, high resume impact.\n"
        "   - Exactly 1 Easy project (difficulty='Easy', estimated_time='1-2 days'): quick turnaround, fun weekend build, low friction to learn a new tool.\n"
        "4. Output MUST be valid JSON conforming strictly to the requested schema.\n"
        "5. Do not include extraneous conversational text outside the JSON output."
    )

    def __init__(self, llm_provider: LLMProvider) -> None:
        self.llm_provider = llm_provider

    def _build_prompt(
        self,
        target_field: str,
        current_skills: Sequence[str] | str,
        newly_added_skills: Sequence[str] = (),
    ) -> str:
        """Construct the prompt for trend research."""
        if isinstance(current_skills, str):
            skills_text = current_skills.strip() or "General Software Development"
        else:
            skills_text = ", ".join(current_skills) if current_skills else "General Software Development"

        new_skills_text = ", ".join(newly_added_skills) if newly_added_skills else "None recently added"

        schema_json = json.dumps(TrendResearchOutput.model_json_schema(), indent=2)

        return (
            f"=== TARGET CAREER FIELD ===\n"
            f"{target_field}\n\n"
            f"=== CURRENT CANDIDATE SKILLS ===\n"
            f"{skills_text}\n\n"
            f"=== RECENTLY DEMONSTRATED SKILLS ===\n"
            f"{new_skills_text}\n\n"
            f"=== JSON SCHEMA ===\n"
            f"Return a single JSON object adhering to this schema:\n"
            f"{schema_json}\n\n"
            f"Return ONLY valid JSON."
        )

    def research_trends(
        self,
        target_field: str,
        current_skills: Sequence[str] | str = "",
        newly_added_skills: Sequence[str] = (),
    ) -> TrendResearchOutput:
        """Research industry trends and return structured analysis with 1-retry fallback."""
        field = target_field.strip() or "Software Engineering"
        prompt = self._build_prompt(field, current_skills, newly_added_skills)

        # Attempt 1 (using search grounding if available)
        raw_response = self.llm_provider.generate(
            prompt=prompt,
            system_instruction=self.SYSTEM_INSTRUCTION,
            json_mode=True,
            use_search=True,
        )

        first_err_msg = ""
        try:
            return self._parse_and_validate(raw_response)
        except (json.JSONDecodeError, ValidationError) as exc:
            first_err_msg = str(exc)
            logger.warning(
                "Initial TrendAgent output failed validation: %s. Retrying once with corrective prompt...",
                first_err_msg,
            )

        # Retry once on parse/validation failure
        corrective_prompt = (
            f"{prompt}\n\n"
            f"CORRECTION REQUIRED:\n"
            f"Your previous output failed validation: {first_err_msg}\n"
            f"Invalid output snippet: {raw_response[:300]}\n"
            f"Please output strictly valid JSON conforming to the schema."
        )

        retry_response = self.llm_provider.generate(
            prompt=corrective_prompt,
            system_instruction=self.SYSTEM_INSTRUCTION,
            json_mode=True,
            use_search=False,
        )

        try:
            return self._parse_and_validate(retry_response)
        except (json.JSONDecodeError, ValidationError) as second_err:
            logger.error("TrendAgent failed after retry: %s", second_err)
            raise LLMParseError(
                f"TrendAgent output failed validation after retry: {second_err}"
            ) from second_err

    def _parse_and_validate(self, raw_text: str) -> TrendResearchOutput:
        """Parse text to JSON and validate against Pydantic model."""
        cleaned_json = extract_json_block(raw_text)
        data = json.loads(cleaned_json)
        return TrendResearchOutput.model_validate(data)
