"""Unit tests for TrendAgent using FakeLLMProvider."""

import json
import pytest
from resume_buddy.agents.llm import FakeLLMProvider, LLMParseError
from resume_buddy.agents.trend_agent import (
    TrendAgent,
    TrendResearchOutput,
    IndustryTrend,
    DomainSuggestion,
)


@pytest.fixture
def valid_trend_json():
    """Sample valid JSON conforming to TrendResearchOutput."""
    return json.dumps({
        "field": "Distributed Systems & Cloud Engineering",
        "trends": [
            {
                "trend_title": "WebAssembly in Serverless Compute",
                "description": "Adoption of Wasm runtimes (Wasmtime, Spin) for near-instant cold starts in serverless microservices.",
                "relevance_to_field": "Replacing traditional container runtimes with lightweight portable binaries.",
                "key_technologies": ["WebAssembly", "WASI", "Rust", "Spin"]
            },
            {
                "trend_title": "Platform Engineering with Ephemeral Environments",
                "description": "Shift towards automated developer platforms providing on-demand staging replicas.",
                "relevance_to_field": "Accelerating deployment feedback loops in distributed systems.",
                "key_technologies": ["Kubernetes", "vcluster", "Crossplane", "ArgoCD"]
            }
        ],
        "suggested_domains": [
            {
                "domain_name": "Edge Consensus Algorithms",
                "why_worth_exploring": "Growing demand for decentralized and multi-region low latency coordination.",
                "suggested_project_ideas": [
                    "Build an edge-optimized key-value store using Raft consensus compiled to WebAssembly."
                ],
                "recommended_learning_resources": [
                    "Raft consensus paper by Diego Ongaro",
                    "Wasmtime documentation"
                ]
            }
        ],
        "recommended_projects": [
            {
                "title": "Wasm-based Distributed KV Store",
                "difficulty": "Core",
                "estimated_time": "1-2 weeks",
                "description": "Multi-node replicated key-value database running within WebAssembly runtimes with Raft consensus.",
                "why_it_helps_resume": "Demonstrates mastery of distributed systems, concurrency, and modern sandboxing runtimes.",
                "technologies_to_use": ["Rust", "Wasmtime", "Raft", "gRPC"]
            },
            {
                "title": "Ephemeral Preview Cluster Operator",
                "difficulty": "Core",
                "estimated_time": "1-2 weeks",
                "description": "Kubernetes CRD operator that dynamically provisions and tears down staging vclusters per PR.",
                "why_it_helps_resume": "Shows deep Kubernetes controller architecture and platform engineering knowledge.",
                "technologies_to_use": ["Go", "Kubernetes Operator SDK", "vcluster"]
            },
            {
                "title": "CLI Tool for Wasm Binary Inspection",
                "difficulty": "Easy",
                "estimated_time": "1-2 days",
                "description": "Fast terminal utility that parses Wasm headers, exports, and imports, displaying size breakdown.",
                "why_it_helps_resume": "Fast demonstration of systems programming fundamentals and CLI UX.",
                "technologies_to_use": ["Rust", "clap", "walrus"]
            }
        ]
    })


def test_trend_agent_happy_path(valid_trend_json):
    """Test TrendAgent parsing valid output on first attempt."""
    fake_llm = FakeLLMProvider(responses=[valid_trend_json])
    agent = TrendAgent(fake_llm)

    result = agent.research_trends(
        target_field="Distributed Systems & Cloud Engineering",
        current_skills=["Python", "Go", "Docker", "Kubernetes"],
        newly_added_skills=["Raft"],
    )

    assert isinstance(result, TrendResearchOutput)
    assert result.field == "Distributed Systems & Cloud Engineering"
    assert len(result.trends) == 2
    assert result.trends[0].trend_title == "WebAssembly in Serverless Compute"
    assert len(result.suggested_domains) == 1
    assert "Edge Consensus" in result.suggested_domains[0].domain_name

    # Verify recommended projects: exactly 2 Core and 1 Easy
    assert len(result.recommended_projects) == 3
    core_projects = [p for p in result.recommended_projects if p.difficulty == "Core"]
    easy_projects = [p for p in result.recommended_projects if p.difficulty == "Easy"]
    assert len(core_projects) == 2
    assert len(easy_projects) == 1
    assert core_projects[0].title == "Wasm-based Distributed KV Store"
    assert easy_projects[0].estimated_time == "1-2 days"

    # Verify search tool was requested on attempt 1
    assert len(fake_llm.call_history) == 1
    assert fake_llm.call_history[0]["use_search"] is True
    assert fake_llm.call_history[0]["json_mode"] is True


def test_trend_agent_retry_on_invalid_json(valid_trend_json):
    """Test TrendAgent recovers when first response is invalid JSON."""
    fake_llm = FakeLLMProvider(responses=[
        "Here are the trends: [not a valid json object",
        valid_trend_json,
    ])
    agent = TrendAgent(fake_llm)

    result = agent.research_trends(
        target_field="AI Engineering",
        current_skills="PyTorch, Transformers",
    )

    assert isinstance(result, TrendResearchOutput)
    assert len(fake_llm.call_history) == 2
    assert "CORRECTION REQUIRED" in fake_llm.call_history[1]["prompt"]


def test_trend_agent_fails_after_retry():
    """Test TrendAgent raises LLMParseError when both attempts fail."""
    fake_llm = FakeLLMProvider(responses=[
        "Invalid attempt 1",
        "Invalid attempt 2",
    ])
    agent = TrendAgent(fake_llm)

    with pytest.raises(LLMParseError):
        agent.research_trends(target_field="Mobile Development")

    assert len(fake_llm.call_history) == 2


def test_trend_agent_markdown_fence_stripping(valid_trend_json):
    """Test TrendAgent handles markdown code blocks."""
    fenced = f"```json\n{valid_trend_json}\n```"
    fake_llm = FakeLLMProvider(responses=[fenced])
    agent = TrendAgent(fake_llm)

    result = agent.research_trends(target_field="Distributed Systems")
    assert len(result.trends) == 2


def test_trend_agent_string_skills():
    """Test TrendAgent formatting string-based skills input."""
    fake_llm = FakeLLMProvider(responses=['{"field": "DevOps", "trends": [], "suggested_domains": []}'])
    agent = TrendAgent(fake_llm)

    result = agent.research_trends(
        target_field="DevOps",
        current_skills="Terraform, AWS, Jenkins",
        newly_added_skills=["GitHub Actions"],
    )

    assert result.field == "DevOps"
    prompt = fake_llm.call_history[0]["prompt"]
    assert "Terraform, AWS, Jenkins" in prompt
    assert "GitHub Actions" in prompt
