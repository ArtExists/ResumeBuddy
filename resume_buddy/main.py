"""Core orchestration pipeline for Resume Buddy."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from resume_buddy.agents.ats_agent import ATSAgent, ATSOptimizationOutput
from resume_buddy.agents.llm import LLMProvider, get_llm_provider
from resume_buddy.agents.trend_agent import TrendAgent, TrendResearchOutput
from resume_buddy.agents.update_agent import ResumeUpdateAgent, ResumeUpdateOutput
from resume_buddy.config import Config, load_config
from resume_buddy.detector import DetectionResult, RepositoryDetector
from resume_buddy.docs_client import GoogleDocsClient, ResumeDocument
from resume_buddy.emailer import Emailer
from resume_buddy.github_client import GitHubClient
from resume_buddy.state import StateManager

logger = logging.getLogger(__name__)


class ResumeBuddyOrchestrator:
    """Orchestrates one complete sync cycle of Resume Buddy."""

    def __init__(
        self,
        config: Config,
        docs_client: Optional[GoogleDocsClient] = None,
        github_client: Optional[GitHubClient] = None,
        state_manager: Optional[StateManager] = None,
        llm_provider: Optional[LLMProvider] = None,
        emailer: Optional[Emailer] = None,
    ) -> None:
        self.config = config
        self.state_manager = state_manager or StateManager(config.app.state_db_path)
        self.docs_client = docs_client or GoogleDocsClient(config.google_docs)
        self.github_client = github_client or GitHubClient(config.github)
        self.llm_provider = llm_provider or get_llm_provider(config.llm)
        self.emailer = emailer or Emailer(config.email)

        self.detector = RepositoryDetector(self.state_manager)
        self.update_agent = ResumeUpdateAgent(self.llm_provider)
        self.trend_agent = TrendAgent(self.llm_provider)
        self.ats_agent = ATSAgent(self.llm_provider)

    def _notify_error(self, step_name: str, error_details: str, dry_run: bool = False) -> None:
        """Send an error alert email if enabled and not in dry-run mode."""
        if not self.config.app.send_error_notifications or dry_run:
            logger.warning("Error alert suppressed (send_error_notifications=%s, dry_run=%s)",
                           self.config.app.send_error_notifications, dry_run)
            return

        try:
            subject = f"{self.config.email.subject_prefix} ⚠️ Alert: Failure at {step_name}"
            html_body, text_body = self.emailer.render_error(step_name, error_details)
            self.emailer.send_email(subject, html_body, text_body, dry_run=False)
            logger.info("Sent error alert email for failure in %s", step_name)
        except Exception as e:
            logger.error("Failed to deliver error alert email: %s", e)

    def run(
        self,
        dry_run: bool = False,
        include_existing: bool = False,
        resume_doc: Optional[ResumeDocument] = None,
    ) -> dict[str, Any]:
        """Execute one end-to-end sync cycle."""
        logger.info("Starting Resume Buddy sync (dry_run=%s, include_existing=%s)...", dry_run, include_existing)
        
        # Validate configuration
        missing = self.config.validate_for_run(
            dry_run=dry_run,
            require_google_docs=(resume_doc is None),
        )
        if missing:
            err_msg = f"Missing required configuration settings: {', '.join(missing)}"
            logger.error(err_msg)
            raise ValueError(err_msg)

        logger.info("Configuration loaded: %s", self.config.safe_summary())

        # Obtain resume document
        if resume_doc is None:
            try:
                logger.info("Fetching Google Doc resume (%s)...", self.config.google_docs.doc_id[:6] + "...")
                resume_doc = self.docs_client.fetch_resume()
                logger.info("Fetched resume titled '%s' with %d sections.", resume_doc.title, len(resume_doc.sections))
            except Exception as exc:
                logger.error("Failed to fetch resume from Google Docs: %s", exc)
                self._notify_error("Google Docs Fetch", str(exc), dry_run=dry_run)
                self.state_manager.record_run(status="FAILED", details=f"Google Docs error: {exc}")
                raise
        else:
            logger.info("Using provided resume '%s' with %d sections.", resume_doc.title, len(resume_doc.sections))

        # Query GitHub repositories
        try:
            logger.info("Fetching GitHub repositories for '%s'...", self.config.github.username)
            current_repos = self.github_client.list_repositories()
            logger.info("Found %d eligible repositories on GitHub.", len(current_repos))
        except Exception as exc:
            logger.error("Failed to fetch GitHub repositories: %s", exc)
            self._notify_error("GitHub Fetch", str(exc), dry_run=dry_run)
            self.state_manager.record_run(status="FAILED", details=f"GitHub error: {exc}")
            raise

        # Check repository diffs
        detection: DetectionResult = self.detector.detect(
            current_repos, include_existing=include_existing
        )

        update_output: Optional[ResumeUpdateOutput] = None
        if detection.has_new_repos:
            logger.info("Detected %d new repository(ies). Enriching with README & language data...",
                        len(detection.new_repositories))
            enriched_repos = [
                self.github_client.enrich_repository(r) for r in detection.new_repositories
            ]

            # Generate resume bullet points and extract skills
            try:
                logger.info("Drafting resume bullet points and extracting skills...")
                update_output = self.update_agent.generate_update(
                    resume_text=resume_doc.full_text,
                    new_repos=enriched_repos,
                )
                logger.info("Drafted bullets for %d projects and %d new skills.",
                            len(update_output.projects), len(update_output.new_skills))
            except Exception as exc:
                logger.error("LLM Update Agent failed: %s", exc)
                self._notify_error("LLM Update Agent", str(exc), dry_run=dry_run)
                self.state_manager.record_run(status="FAILED", details=f"LLM Update Agent error: {exc}")
                raise
        else:
            if detection.is_first_run:
                logger.info("First run baseline established with %d repos. No new repos to add.",
                            len(detection.baseline_repositories))
            else:
                logger.info("No new repositories found since last run.")
            update_output = ResumeUpdateOutput(projects=[], new_skills=[])

        # Research industry trends
        try:
            logger.info("Researching industry trends for field: '%s'...", self.config.app.target_field)
            skills_text = (
                resume_doc.get_section(self.config.google_docs.skills_heading)
                or resume_doc.get_section("Skills")
                or resume_doc.get_section("Technical Skills")
                or resume_doc.full_text[:400]
            )
            trend_output: TrendResearchOutput = self.trend_agent.research_trends(
                target_field=self.config.app.target_field,
                current_skills=skills_text,
                newly_added_skills=update_output.new_skills,
            )
            logger.info("Retrieved %d trends and %d domain suggestions.",
                        len(trend_output.trends), len(trend_output.suggested_domains))
        except Exception as exc:
            logger.error("LLM Trend Agent failed: %s", exc)
            self._notify_error("LLM Trend Agent", str(exc), dry_run=dry_run)
            self.state_manager.record_run(status="FAILED", details=f"LLM Trend Agent error: {exc}")
            raise

        # Optimize existing resume descriptions for ATS
        ats_output: Optional[ATSOptimizationOutput] = None
        try:
            logger.info("Optimizing resume descriptions for ATS filters...")
            ats_output = self.ats_agent.optimize_resume_descriptions(
                resume_text=resume_doc.full_text,
                target_field=self.config.app.target_field,
            )
            logger.info("ATS optimization complete. Score: %d/100, optimized %d bullets.",
                        ats_output.overall_ats_score, len(ats_output.optimized_bullets))
        except Exception as exc:
            logger.warning("ATS optimization skipped due to error: %s", exc)

        # Build and deliver report
        try:
            logger.info("Rendering email report...")
            html_body, text_body = self.emailer.render_report(
                update_data=update_output,
                trend_data=trend_output,
                ats_data=ats_output,
                target_field=self.config.app.target_field,
            )

            subject_status = f"{len(update_output.projects)} New Project(s)" if detection.has_new_repos else "No New Projects"
            subject = f"{self.config.email.subject_prefix} {subject_status} | Trends for {self.config.app.target_field}"

            self.emailer.send_email(
                subject=subject,
                html_content=html_body,
                text_content=text_body,
                dry_run=dry_run,
            )
        except Exception as exc:
            logger.error("Email delivery failed: %s", exc)
            self.state_manager.record_run(status="FAILED", details=f"Email delivery error: {exc}")
            raise

        # 9. Record state updates
        new_count = len(detection.new_repositories)
        if not dry_run and detection.has_new_repos:
            self.state_manager.record_repositories(detection.new_repositories, is_baseline=False)

        run_id = self.state_manager.record_run(
            status="SUCCESS",
            new_repos_count=new_count,
            details=f"Processed sync cycle. New repos: {new_count}. Dry run: {dry_run}.",
        )

        logger.info("Resume Buddy cycle completed successfully (Run ID: %d).", run_id)
        return {
            "status": "SUCCESS",
            "run_id": run_id,
            "is_first_run": detection.is_first_run,
            "new_repos_count": new_count,
            "new_skills_count": len(update_output.new_skills),
            "trends_count": len(trend_output.trends),
            "ats_optimized_count": len(ats_output.optimized_bullets) if ats_output else 0,
            "ats_score": ats_output.overall_ats_score if ats_output else None,
            "dry_run": dry_run,
        }
