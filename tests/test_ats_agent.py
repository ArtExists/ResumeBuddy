"""Unit tests for ATSAgent using FakeLLMProvider."""

import json
import pytest
from resume_buddy.agents.ats_agent import (
    ATSAgent,
    ATSOptimizationOutput,
    ATSOptimizedBullet,
)
from resume_buddy.agents.llm import FakeLLMProvider, LLMParseError


@pytest.fixture
def valid_ats_json():
    """Sample valid JSON conforming to ATSOptimizationOutput."""
    return json.dumps({
        "target_field": "Cloud & Distributed Systems",
        "overall_ats_score": 88,
        "optimized_bullets": [
            {
                "original_description": "Worked on the microservices backend and made database queries faster.",
                "ats_optimized_description": "Architected distributed PostgreSQL indexing pipeline, slashing p99 query latency by 45% across 20+ microservices.",
                "action_verb": "Architected",
                "keywords_matched": ["PostgreSQL", "Distributed Systems", "Latency Optimization", "Microservices"],
                "ats_impact_rationale": "Replaced passive phrasing ('worked on') with quantifiable performance metrics and high-priority database keywords."
            },
            {
                "original_description": "Responsible for deploying apps with Docker and Kubernetes.",
                "ats_optimized_description": "Automated zero-downtime Kubernetes CI/CD deployment workflows utilizing Docker and Helm, reducing release cycle time by 60%.",
                "action_verb": "Automated",
                "keywords_matched": ["Kubernetes", "Docker", "CI/CD", "Helm", "Zero-Downtime Deployment"],
                "ats_impact_rationale": "Transformed passive responsibility statement into an action-driven impact metric with DevOps keywords."
            }
        ],
        "top_recommended_keywords": [
            "gRPC", "Terraform", "Kafka", "Prometheus", "Service Mesh"
        ],
        "formatting_recommendations": [
            "Maintain standard section headers (Experience, Projects, Education) for parser compatibility.",
            "Avoid multi-column tables or text boxes which can scramble text order in legacy ATS parsers."
        ]
    })


def test_ats_agent_happy_path(valid_ats_json):
    """Test ATSAgent parsing valid JSON on first attempt."""
    fake_llm = FakeLLMProvider(responses=[valid_ats_json])
    agent = ATSAgent(fake_llm)

    result = agent.optimize_resume_descriptions(
        resume_text="Experience: Worked on backend. Deployed Docker apps.",
        target_field="Cloud & Distributed Systems",
    )

    assert isinstance(result, ATSOptimizationOutput)
    assert result.overall_ats_score == 88
    assert len(result.optimized_bullets) == 2
    assert result.optimized_bullets[0].action_verb == "Architected"
    assert "PostgreSQL" in result.optimized_bullets[0].keywords_matched
    assert len(result.top_recommended_keywords) == 5
    assert len(fake_llm.call_history) == 1
    assert fake_llm.call_history[0]["json_mode"] is True


def test_ats_agent_retry_on_invalid_json(valid_ats_json):
    """Test ATSAgent recovers when first response is invalid JSON."""
    fake_llm = FakeLLMProvider(responses=[
        "This is not a JSON object {broken...",
        valid_ats_json,
    ])
    agent = ATSAgent(fake_llm)

    result = agent.optimize_resume_descriptions(
        resume_text="My old resume text...",
        target_field="AI Engineering",
    )

    assert isinstance(result, ATSOptimizationOutput)
    assert len(fake_llm.call_history) == 2
    assert "CORRECTION REQUIRED" in fake_llm.call_history[1]["prompt"]


def test_ats_agent_fails_after_retry():
    """Test ATSAgent raises LLMParseError when both attempts fail."""
    fake_llm = FakeLLMProvider(responses=[
        "Invalid attempt 1",
        "Invalid attempt 2",
    ])
    agent = ATSAgent(fake_llm)

    with pytest.raises(LLMParseError):
        agent.optimize_resume_descriptions(resume_text="Some text")

    assert len(fake_llm.call_history) == 2


def test_ats_agent_markdown_fence_stripping(valid_ats_json):
    """Test ATSAgent handles markdown code blocks."""
    fenced = f"```json\n{valid_ats_json}\n```"
    fake_llm = FakeLLMProvider(responses=[fenced])
    agent = ATSAgent(fake_llm)

    result = agent.optimize_resume_descriptions(resume_text="Some text")
    assert result.overall_ats_score == 88
    assert len(result.optimized_bullets) == 2


def test_ats_agent_optimize_single_description():
    """Test ATSAgent single bullet optimization for interactive UI sandbox."""
    single_json = json.dumps({
        "original_description": "Built a login system.",
        "ats_optimized_description": "Engineered OAuth2.0 authentication service with JWT token verification, supporting 10k daily active users.",
        "action_verb": "Engineered",
        "keywords_matched": ["OAuth2.0", "JWT", "Authentication", "Security"],
        "ats_impact_rationale": "Added security protocols, scale metrics, and strong action verb."
    })
    fake_llm = FakeLLMProvider(responses=[single_json])
    agent = ATSAgent(fake_llm)

    bullet = agent.optimize_single_description(
        description="Built a login system.",
        target_field="Backend Engineering",
    )

    assert isinstance(bullet, ATSOptimizedBullet)
    assert bullet.action_verb == "Engineered"
    assert "OAuth2.0" in bullet.keywords_matched
