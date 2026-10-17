"""Agents package for Resume Buddy."""

from resume_buddy.agents.ats_agent import (
    ATSAgent,
    ATSOptimizationOutput,
    ATSOptimizedBullet,
)
from resume_buddy.agents.trend_agent import (
    DomainSuggestion,
    IndustryTrend,
    RecommendedProject,
    TrendAgent,
    TrendResearchOutput,
)
from resume_buddy.agents.update_agent import (
    ProjectBullet,
    ResumeUpdateAgent,
    ResumeUpdateOutput,
)

__all__ = [
    "ATSAgent",
    "ATSOptimizationOutput",
    "ATSOptimizedBullet",
    "DomainSuggestion",
    "IndustryTrend",
    "ProjectBullet",
    "RecommendedProject",
    "ResumeUpdateAgent",
    "ResumeUpdateOutput",
    "TrendAgent",
    "TrendResearchOutput",
]
