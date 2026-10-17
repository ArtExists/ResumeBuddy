"""LLM agent for evaluating resume descriptions and transforming them into ATS-friendly descriptions."""

from __future__ import annotations

import json
import logging
from typing import Optional
from pydantic import BaseModel, Field, ValidationError

from resume_buddy.agents.llm import LLMParseError, LLMProvider
from resume_buddy.agents.update_agent import extract_json_block

logger = logging.getLogger(__name__)


class ATSOptimizedBullet(BaseModel):
    """An individual resume description rewritten for ATS compatibility."""
    original_description: str = Field(..., description="The original description or bullet from the resume")
    ats_optimized_description: str = Field(
        ...,
        description="The rewritten description using strong action verbs, quantifiable metrics, and industry keywords",
    )
    action_verb: str = Field(..., description="The primary strong action verb used at the start (e.g. Architected, Streamlined)")
    keywords_matched: list[str] = Field(
        default_factory=list,
        description="Relevant technical skills, frameworks, or industry terms injected/highlighted",
    )
    ats_impact_rationale: str = Field(
        ...,
        description="Why this rewritten version scores higher on ATS filters (e.g. quantifiable metrics, eliminated passive voice)",
    )


class ATSOptimizationOutput(BaseModel):
    """Strict JSON schema returned by the ATS Optimizer Agent."""
    target_field: str = Field(..., description="The career field or role targeted for ATS keyword optimization")
    overall_ats_score: int = Field(
        ...,
        ge=0,
        le=100,
        description="Estimated ATS compatibility score (0-100) based on keyword density, metrics, and phrasing",
    )
    optimized_bullets: list[ATSOptimizedBullet] = Field(
        default_factory=list,
        description="List of ATS-optimized descriptions transformed from the resume",
    )
    top_recommended_keywords: list[str] = Field(
        default_factory=list,
        description="High-value industry keywords that should appear in the candidate's resume for this role",
    )
    formatting_recommendations: list[str] = Field(
        default_factory=list,
        description="Actionable tips for maximizing ATS readability (e.g. standard headers, clean dates, no tables)",
    )


class ATSAgent:
    """Agent that extracts and optimizes resume descriptions for Applicant Tracking Systems (ATS)."""

    SYSTEM_INSTRUCTION = (
        "You are an elite Technical Talent Recruiter and certified Applicant Tracking Systems (ATS) algorithm specialist.\n"
        "Your task is to analyze candidate resume descriptions and rewrite them into high-scoring, ATS-optimized bullet points.\n\n"
        "STRICT CONSTRAINTS:\n"
        "1. Extract the main project, work experience, and achievement descriptions from the provided resume text.\n"
        "2. Rewrite each description into an ATS-friendly powerhouse following the Google XYZ formula:\n"
        "   'Accomplished [X] as measured by [Y], by doing [Z]'.\n"
        "3. Every bullet MUST start with a strong, definitive past-tense action verb (e.g., 'Architected', 'Engineered', 'Streamlined', 'Automated', 'Scaled').\n"
        "4. Remove passive, weak phrases (e.g., 'Responsible for', 'Worked on', 'Helped with', 'Assisted in').\n"
        "5. Maximize ATS keyword density by injecting standard industry technologies, protocols, and technical competencies relevant to the target career field.\n"
        "6. Calculate an estimated 'overall_ats_score' (0-100), identify 'top_recommended_keywords' that the candidate should add, and give clear 'formatting_recommendations'.\n"
        "7. Output MUST be strictly valid JSON conforming to the requested schema with no outside conversational text."
    )

    def __init__(self, llm_provider: LLMProvider) -> None:
        self.llm_provider = llm_provider

    def _build_prompt(self, resume_text: str, target_field: str) -> str:
        """Construct the prompt for ATS description optimization."""
        schema_json = json.dumps(ATSOptimizationOutput.model_json_schema(), indent=2)
        cleaned_resume = resume_text.strip() or "No resume content provided."

        return (
            f"=== TARGET CAREER ROLE / FIELD ===\n"
            f"{target_field}\n\n"
            f"=== CANDIDATE RESUME TEXT ===\n"
            f"{cleaned_resume}\n\n"
            f"=== JSON SCHEMA ===\n"
            f"Return a single JSON object adhering strictly to this schema:\n"
            f"{schema_json}\n\n"
            f"Return ONLY valid JSON."
        )

    def optimize_resume_descriptions(
        self,
        resume_text: str,
        target_field: str = "Software Engineering",
    ) -> ATSOptimizationOutput:
        """Analyze and rewrite resume descriptions into ATS-friendly formats with 1-retry fallback."""
        field = target_field.strip() or "Software Engineering"
        prompt = self._build_prompt(resume_text, field)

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
                "Initial ATSAgent output failed validation: %s. Retrying once with corrective prompt...",
                first_err_msg,
            )

        # Retry once with explicit corrective prompt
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
        )

        try:
            return self._parse_and_validate(retry_response)
        except (json.JSONDecodeError, ValidationError) as second_err:
            logger.error("ATSAgent failed after retry: %s", second_err)
            raise LLMParseError(
                f"ATSAgent output failed validation after retry: {second_err}"
            ) from second_err

    def optimize_single_description(
        self,
        description: str,
        target_field: str = "Software Engineering",
    ) -> ATSOptimizedBullet:
        """Helper to optimize a single bullet description on the fly (for interactive UI sandbox)."""
        field = target_field.strip() or "Software Engineering"
        schema_json = json.dumps(ATSOptimizedBullet.model_json_schema(), indent=2)

        prompt = (
            f"=== TARGET CAREER FIELD ===\n"
            f"{field}\n\n"
            f"=== SINGLE RESUME DESCRIPTION TO OPTIMIZE ===\n"
            f"{description.strip()}\n\n"
            f"=== JSON SCHEMA ===\n"
            f"Return a single JSON object adhering strictly to this schema:\n"
            f"{schema_json}\n\n"
            f"Return ONLY valid JSON."
        )

        raw_response = self.llm_provider.generate(
            prompt=prompt,
            system_instruction=self.SYSTEM_INSTRUCTION,
            json_mode=True,
        )

        cleaned_json = extract_json_block(raw_response)
        try:
            data = json.loads(cleaned_json)
            return ATSOptimizedBullet.model_validate(data)
        except Exception:
            # Fallback retry once
            retry_raw = self.llm_provider.generate(
                prompt=f"{prompt}\n\nCORRECTION: Return only valid JSON conforming to the schema.",
                system_instruction=self.SYSTEM_INSTRUCTION,
                json_mode=True,
            )
            data = json.loads(extract_json_block(retry_raw))
            return ATSOptimizedBullet.model_validate(data)

    def _parse_and_validate(self, raw_text: str) -> ATSOptimizationOutput:
        """Parse raw response to JSON and validate against ATSOptimizationOutput."""
        cleaned_json = extract_json_block(raw_text)
        data = json.loads(cleaned_json)
        return ATSOptimizationOutput.model_validate(data)
