"""Unit tests for LLM provider interface and ResumeUpdateAgent using FakeLLMProvider."""

import json
import pytest
from resume_buddy.config import LLMConfig
from resume_buddy.github_client import Repository
from resume_buddy.agents.llm import (
    FakeLLMProvider,
    GeminiProvider,
    MistralProvider,
    FallbackLLMProvider,
    LLMAuthError,
    LLMError,
    LLMParseError,
    LLMRateLimitError,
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


def test_mistral_provider_auth_error_on_missing_key():
    """Test that MistralProvider raises LLMAuthError if API key is empty."""
    with pytest.raises(LLMAuthError, match="MISTRAL_API_KEY must be provided"):
        MistralProvider(api_key="")


def test_mistral_provider_generate_success(monkeypatch):
    """Test successful API call to Mistral REST API."""
    import httpx

    captured_requests = []

    def mock_post(self, url, headers=None, json=None, timeout=None):
        captured_requests.append({"url": url, "headers": headers, "json": json})
        response_json = {
            "choices": [
                {
                    "message": {
                        "content": "Hello from Mistral model!"
                    }
                }
            ]
        }
        return httpx.Response(status_code=200, json=response_json)

    monkeypatch.setattr(httpx.Client, "post", mock_post)

    provider = MistralProvider(api_key="mistral_secret_key", model="mistral-small-latest")
    result = provider.generate("Test prompt", system_instruction="Act as an expert")

    assert result == "Hello from Mistral model!"
    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req["url"] == "https://api.mistral.ai/v1/chat/completions"
    assert req["headers"]["Authorization"] == "Bearer mistral_secret_key"
    assert req["json"]["model"] == "mistral-small-latest"
    assert req["json"]["messages"][0] == {"role": "system", "content": "Act as an expert"}
    assert req["json"]["messages"][1] == {"role": "user", "content": "Test prompt"}


def test_mistral_provider_generate_json_mode(monkeypatch):
    """Test that json_mode passes response_format type json_object to Mistral."""
    import httpx

    captured_requests = []

    def mock_post(self, url, headers=None, json=None, timeout=None):
        captured_requests.append(json)
        return httpx.Response(status_code=200, json={"choices": [{"message": {"content": '{"status": "ok"}'}}]})

    monkeypatch.setattr(httpx.Client, "post", mock_post)

    provider = MistralProvider(api_key="key_123")
    res = provider.generate("Give json", json_mode=True)
    assert res == '{"status": "ok"}'
    assert captured_requests[0]["response_format"] == {"type": "json_object"}


def test_mistral_provider_rate_limit_error(monkeypatch):
    """Test that HTTP 429 raises LLMRateLimitError."""
    import httpx

    def mock_post(self, url, headers=None, json=None, timeout=None):
        return httpx.Response(status_code=429, text="Rate limit exceeded")

    monkeypatch.setattr(httpx.Client, "post", mock_post)

    provider = MistralProvider(api_key="key_123", max_retries=1, retry_delay_seconds=0.01)
    with pytest.raises(LLMRateLimitError, match="Mistral API rate limit or quota exceeded"):
        provider.generate("Test")


def test_mistral_provider_auth_error_http_401(monkeypatch):
    """Test that HTTP 401 raises LLMAuthError."""
    import httpx

    def mock_post(self, url, headers=None, json=None, timeout=None):
        return httpx.Response(status_code=401, text="Unauthorized: Invalid key")

    monkeypatch.setattr(httpx.Client, "post", mock_post)

    provider = MistralProvider(api_key="invalid_key", max_retries=1, retry_delay_seconds=0.01)
    with pytest.raises(LLMAuthError, match="Mistral API authentication failed"):
        provider.generate("Test")


def test_fallback_llm_provider_primary_success():
    """Test FallbackLLMProvider uses primary if primary succeeds."""
    primary = FakeLLMProvider(responses=["Primary response"])
    fallback = FakeLLMProvider(responses=["Fallback response"])

    orchestrator = FallbackLLMProvider(primary=primary, fallback=fallback)
    result = orchestrator.generate("Hello")

    assert result == "Primary response"
    assert len(fallback.call_history) == 0


def test_fallback_llm_provider_triggers_on_primary_failure():
    """Test FallbackLLMProvider falls back to secondary when primary raises error."""
    class FailingProvider(FakeLLMProvider):
        def generate(self, *args, **kwargs):
            raise LLMRateLimitError("Gemini quota exceeded (HTTP 429)")

    primary = FailingProvider()
    fallback = FakeLLMProvider(responses=["Fallback handled successfully!"])

    orchestrator = FallbackLLMProvider(primary=primary, fallback=fallback, primary_name="Gemini", fallback_name="Mistral")
    result = orchestrator.generate("Test prompt")

    assert result == "Fallback handled successfully!"
    assert len(fallback.call_history) == 1
    assert fallback.call_history[0]["prompt"] == "Test prompt"


def test_fallback_llm_provider_fails_when_both_fail():
    """Test that FallbackLLMProvider raises LLMError if both primary and fallback fail."""
    class FailingProvider(FakeLLMProvider):
        def __init__(self, err_msg):
            super().__init__()
            self.err_msg = err_msg

        def generate(self, *args, **kwargs):
            raise LLMError(self.err_msg)

    primary = FailingProvider("Gemini quota exhausted")
    fallback = FailingProvider("Mistral rate limited")

    orchestrator = FallbackLLMProvider(primary=primary, fallback=fallback)
    with pytest.raises(LLMError, match="Both primary .* and fallback .* failed"):
        orchestrator.generate("Test prompt")


def test_get_llm_provider_returns_fallback_provider():
    """Test get_llm_provider automatically wraps Gemini and Mistral in FallbackLLMProvider."""
    cfg = LLMConfig(
        provider="gemini",
        api_key="gemini_key_123",
        mistral_api_key="mistral_key_456",
        fallback_provider="mistral",
    )
    provider = get_llm_provider(cfg)
    assert isinstance(provider, FallbackLLMProvider)
    assert isinstance(provider.primary, GeminiProvider)
    assert isinstance(provider.fallback, MistralProvider)


def test_get_llm_provider_mistral_only():
    """Test get_llm_provider returns MistralProvider when provider='mistral'."""
    cfg = LLMConfig(
        provider="mistral",
        mistral_api_key="mistral_key_456",
        mistral_model="mistral-small-latest",
    )
    provider = get_llm_provider(cfg)
    assert isinstance(provider, MistralProvider)
    assert provider.model == "mistral-small-latest"

