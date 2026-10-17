"""Email delivery module using Jinja2 templates and SMTP with STARTTLS."""

from __future__ import annotations

import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import logging
from pathlib import Path
import smtplib
import time
from typing import Any, Optional

from jinja2 import Environment, FileSystemLoader

from resume_buddy.agents.ats_agent import ATSOptimizationOutput
from resume_buddy.agents.trend_agent import TrendResearchOutput
from resume_buddy.agents.update_agent import ResumeUpdateOutput
from resume_buddy.config import SMTPConfig

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


class EmailError(Exception):
    """Base exception for email operations."""
    pass


class EmailAuthError(EmailError):
    """Raised when SMTP authentication fails."""
    pass


class EmailDeliveryError(EmailError):
    """Raised when email cannot be delivered."""
    pass


class Emailer:
    """Renders and delivers HTML & plain-text emails via SMTP with STARTTLS."""

    def __init__(
        self,
        config: SMTPConfig,
        template_dir: Optional[Path] = None,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
    ) -> None:
        self.config = config
        self.template_dir = template_dir or DEFAULT_TEMPLATE_DIR
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

        self.jinja_env = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=True,
        )

    def render_report(
        self,
        update_data: Optional[ResumeUpdateOutput] = None,
        trend_data: Optional[TrendResearchOutput] = None,
        ats_data: Optional[ATSOptimizationOutput] = None,
        target_field: str = "Software Engineering",
        run_time: Optional[str] = None,
    ) -> tuple[str, str]:
        """Render the sync report into HTML and plain-text formats."""
        now_str = run_time or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        projects = [p.model_dump() for p in update_data.projects] if update_data else []
        new_skills = list(update_data.new_skills) if update_data else []
        trends = [t.model_dump() for t in trend_data.trends] if trend_data else []
        domains = [d.model_dump() for d in trend_data.suggested_domains] if trend_data else []
        recommended_projects = [p.model_dump() for p in trend_data.recommended_projects] if trend_data else []
        ats_dict = ats_data.model_dump() if ats_data else None
        field_name = trend_data.field if trend_data and trend_data.field else target_field

        has_new_repos = len(projects) > 0
        subject_status = f"{len(projects)} New Project(s)" if has_new_repos else "No New Projects"
        subject = f"{self.config.subject_prefix} {subject_status} | Trends for {field_name}"

        context = {
            "subject": subject,
            "target_field": field_name,
            "run_time": now_str,
            "projects": projects,
            "new_skills": new_skills,
            "trends": trends,
            "domains": domains,
            "recommended_projects": recommended_projects,
            "ats_data": ats_dict,
        }

        html_tmpl = self.jinja_env.get_template("email.html")
        text_tmpl = self.jinja_env.get_template("email.txt")

        return html_tmpl.render(context), text_tmpl.render(context)

    def render_error(
        self,
        error_step: str,
        error_details: str,
        run_time: Optional[str] = None,
    ) -> tuple[str, str]:
        """Render an error alert email into HTML and plain-text formats."""
        now_str = run_time or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        context = {
            "error_step": error_step,
            "error_details": error_details,
            "run_time": now_str,
        }

        html_tmpl = self.jinja_env.get_template("error_email.html")
        text_tmpl = self.jinja_env.get_template("error_email.txt")

        return html_tmpl.render(context), text_tmpl.render(context)

    def send_email(
        self,
        subject: str,
        html_content: str,
        text_content: str,
        recipient: Optional[str] = None,
        dry_run: bool = False,
        smtp_client: Optional[smtplib.SMTP] = None,
    ) -> bool:
        """Deliver the email to the recipient or print it if dry_run is True."""
        to_email = recipient or self.config.notification_email
        if not to_email:
            raise ValueError("Recipient notification_email must be provided or configured.")

        from_email = self.config.user or "no-reply@resumebuddy.local"

        if dry_run:
            print("\n" + "=" * 65)
            print("[DRY RUN] EMAIL PREVIEW (No email sent via SMTP)")
            print("=" * 65)
            print(f"From:    {from_email}")
            print(f"To:      {to_email}")
            print(f"Subject: {subject}")
            print("-" * 65)
            print(text_content)
            print("=" * 65 + "\n")
            logger.info("Dry run email printed to stdout.")
            return True

        # Build multipart message
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = from_email
        msg["To"] = to_email
        msg["Date"] = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")

        msg.attach(MIMEText(text_content, "plain", "utf-8"))
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        if smtp_client is not None:
            # Use provided mock or existing client (for unit tests)
            smtp_client.send_message(msg)
            return True

        last_exception: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info(
                    "Connecting to SMTP server %s:%d (attempt %d/%d)...",
                    self.config.host,
                    self.config.port,
                    attempt,
                    self.max_retries,
                )
                # Select SSL (port 465) or STARTTLS (port 587/25)
                if self.config.port == 465:
                    server_factory = smtplib.SMTP_SSL(self.config.host, self.config.port, timeout=20.0)
                else:
                    server_factory = smtplib.SMTP(self.config.host, self.config.port, timeout=20.0)

                with server_factory as server:
                    server.ehlo()
                    if self.config.port != 465:
                        server.starttls()
                        server.ehlo()

                    if self.config.user and self.config.password:
                        # Clean user and strip spaces (Google displays App Passwords with spaces like 'abcd efgh ijkl mnop')
                        user = self.config.user.strip()
                        password = self.config.password.replace(" ", "").strip()
                        server.login(user, password)

                    server.send_message(msg)
                    logger.info("Email delivered successfully to %s", to_email)
                    return True

            except smtplib.SMTPAuthenticationError as e:
                logger.error("SMTP Authentication failed: %s", e)
                raise EmailAuthError(
                    f"SMTP authentication failed: {e}. "
                    "For Gmail, note that standard account passwords are not accepted. "
                    "You must use a 16-character Google App Password (generated at https://myaccount.google.com/apppasswords)."
                ) from e
            except smtplib.SMTPServerDisconnected as e:
                last_exception = e
                logger.warning(
                    "SMTP connection closed on attempt %d: %s. "
                    "(Note: Gmail terminates connections immediately if a standard account password is used instead of a 16-character App Password).",
                    attempt,
                    e,
                )
            except Exception as e:
                last_exception = e
                logger.warning("SMTP delivery attempt %d failed: %s", attempt, e)

            if attempt < self.max_retries:
                time.sleep(self.backoff_factor ** attempt)

        raise EmailDeliveryError(
            f"Failed to deliver email after {self.max_retries} attempts: {last_exception}. "
            "If using Gmail, ensure 2-Step Verification is enabled and you generated a 16-character App Password at https://myaccount.google.com/apppasswords."
        ) from last_exception
