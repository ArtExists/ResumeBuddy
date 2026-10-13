"""Unit tests for LLM provider interface and ResumeUpdateAgent using FakeLLMProvider."""

import json
import pytest
from resume_buddy.config import LLMConfig
from resume_buddy.github_client import Repository
from resume_buddy.agents.llm import (
    FakeLLMProvider,
    GeminiProvider,
    LLMAuthError,
    LLMParseError,
    get_llm_provider,
)
from resume_buddy.agents.update_agent import (
    ResumeUpdateAgent,
    ResumeUpdateOutput,
    ProjectBullet,
)


@pytest.fixture
def sample_repositories():
    """Fixture providing mock new repositories."""
    return [
        Repository(
            id=101,
            name="distributed-task-worker",
            full_name="octocat/distributed-task-worker",
            html_url="https://github.com/octocat/distributed-task-worker",
            description="Asynchronous distributed job worker queue with Redis and Raft",
            languages={"Go": 32000, "Docker": 1200},
            readme="# Distributed Task Worker\nProcesses 10,000 tasks/sec.",
        )
    ]


@pytest.fixture
def valid_update_json():
    """Valid JSON matching ResumeUpdateOutput schema."""
    return json.dumps({
        "projects": [
            {
                "project_name": "distributed-task-worker",
                "repo_url": "https://github.com/octocat/distributed-task-worker",
                "bullets": [
                    "Engineered asynchronous job worker queue processing 10k jobs/sec by implementing Redis streams and Raft consensus.",
                    "Reduced pipeline latency by 45% through batch task scheduling and zero-allocation Go routines."
                ],
                "technologies_used": ["Go", "Redis", "Raft", "Docker"]
            }
        ],
        "new_skills": ["Raft Consensus", "Redis Streams", "Zero-allocation Go"]
    })


def test_update_agent_happy_path(sample_repositories, valid_update_json):
    """Test ResumeUpdateAgent successfully parsing valid LLM output on first attempt."""
    fake_llm = FakeLLMProvider(responses=[valid_update_json])
    agent = ResumeUpdateAgent(fake_llm)

    result = agent.generate_update(
        resume_text="Existing resume with Python and Django.",
        new_repos=sample_repositories,
    )

    assert isinstance(result, ResumeUpdateOutput)
    assert len(result.projects) == 1
    proj = result.projects[0]
    assert proj.project_name == "distributed-task-worker"
    assert len(proj.bullets) == 2
    assert "Redis streams" in proj.bullets[0]
    assert "Raft Consensus" in result.new_skills

    # Verify FakeLLM was called once
    assert len(fake_llm.call_history) == 1
    prompt_sent = fake_llm.call_history[0]["prompt"]
    assert "distributed-task-worker" in prompt_sent
    assert "Existing resume with Python and Django" in prompt_sent


def test_update_agent_retry_on_invalid_json(sample_repositories, valid_update_json):
    """Test that ResumeUpdateAgent retries once upon malformed JSON and succeeds."""
    # First response is invalid, second response is valid
    fake_llm = FakeLLMProvider(responses=[
        "Here is the JSON: { malformed json: not valid ...",
        valid_update_json,
    ])
    agent = ResumeUpdateAgent(fake_llm)

    result = agent.generate_update(
        resume_text="Existing resume text.",
        new_repos=sample_repositories,
    )

    assert isinstance(result, ResumeUpdateOutput)
    assert len(result.projects) == 1
    assert len(fake_llm.call_history) == 2  # Proves 1 retry occurred!
    assert "CORRECTION REQUIRED" in fake_llm.call_history[1]["prompt"]


def test_update_agent_fails_after_retry_exhausted(sample_repositories):
    """Test that LLMParseError is raised when retry also fails."""
    fake_llm = FakeLLMProvider(responses=[
        "Bad output 1",
        "Bad output 2",
    ])
    agent = ResumeUpdateAgent(fake_llm)

    with pytest.raises(LLMParseError):
        agent.generate_update(
            resume_text="Existing resume.",
            new_repos=sample_repositories,
        )

    assert len(fake_llm.call_history) == 2


def test_update_agent_empty_repos_returns_empty():
    """Test passing empty repo list immediately returns empty output without calling LLM."""
    fake_llm = FakeLLMProvider()
    agent = ResumeUpdateAgent(fake_llm)

    result = agent.generate_update(
        resume_text="Existing resume.",
        new_repos=[],
    )

    assert result.projects == []
    assert result.new_skills == []
    assert len(fake_llm.call_history) == 0


def test_markdown_code_fence_stripping(sample_repositories, valid_update_json):
    """Test that JSON wrapped in markdown ```json ... ``` code fence is properly extracted."""
    fenced_response = f"```json\n{valid_update_json}\n```"
    fake_llm = FakeLLMProvider(responses=[fenced_response])
    agent = ResumeUpdateAgent(fake_llm)

    result = agent.generate_update(
        resume_text="Existing resume.",
        new_repos=sample_repositories,
    )

    assert len(result.projects) == 1
    assert result.projects[0].project_name == "distributed-task-worker"


def test_get_llm_provider_factory():
    """Test LLM provider factory instantiating expected providers."""
    fake_cfg = LLMConfig(provider="fake")
    provider = get_llm_provider(fake_cfg)
    assert isinstance(provider, FakeLLMProvider)

    gemini_cfg = LLMConfig(provider="gemini", api_key="test_key_123")
    gemini_provider = get_llm_provider(gemini_cfg)
    assert isinstance(gemini_provider, GeminiProvider)

    with pytest.raises(ValueError, match="Unsupported LLM provider"):
        get_llm_provider(LLMConfig(provider="unsupported_provider"))


def test_gemini_provider_auth_error_on_missing_key():
    """Test that GeminiProvider raises LLMAuthError if API key is empty."""
    with pytest.raises(LLMAuthError, match="GEMINI_API_KEY must be provided"):
        GeminiProvider(api_key="")
