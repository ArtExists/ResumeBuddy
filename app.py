"""Streamlit Web Application for ResumeBuddy.

Enables developers to connect GitHub repositories, parse resumes from uploaded
files (PDF, DOCX) or Google Docs, optimize bullet points for ATS filters,
and explore market-aligned career trends.
"""

from __future__ import annotations

import io
import json
import logging
import os
import sys
from pathlib import Path
from typing import Optional

# Ensure the local repository root takes precedence over any pre-installed site-packages
_REPO_ROOT = str(Path(__file__).resolve().parent)
if _REPO_ROOT not in sys.path or sys.path[0] != _REPO_ROOT:
    sys.path.insert(0, _REPO_ROOT)

import streamlit as st
import streamlit.components.v1 as components

from resume_buddy.agents.ats_agent import ATSAgent, ATSOptimizationOutput, ATSOptimizedBullet
from resume_buddy.agents.llm import GeminiProvider, LLMProvider, get_llm_provider
from resume_buddy.agents.trend_agent import TrendAgent, TrendResearchOutput
from resume_buddy.agents.update_agent import ResumeUpdateAgent, ResumeUpdateOutput
from resume_buddy.config import (
    AppConfig,
    Config,
    GitHubConfig,
    GoogleDocsConfig,
    LLMConfig,
    SMTPConfig,
    load_config,
)
from resume_buddy.detector import DetectionResult, RepositoryDetector
from resume_buddy.docs_client import GoogleDocsClient, ResumeDocument
from resume_buddy.emailer import Emailer
from resume_buddy.github_client import GitHubClient
from resume_buddy.resume_parser import parse_resume_file
from resume_buddy.state import StateManager

logger = logging.getLogger("resume_buddy_app")

st.set_page_config(
    page_title="Resume Buddy",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom Design Styles
st.markdown(
    """
    <style>
    /* Gradient Header */
    .main-title {
        font-size: 2.2rem;
        font-weight: 800;
        background: linear-gradient(90deg, #1e40af, #3b82f6, #06b6d4);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 0.2rem;
    }
    .sub-title {
        color: #475569;
        font-size: 1rem;
        margin-bottom: 1.5rem;
    }
    .metric-card {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 8px;
        padding: 16px;
        text-align: center;
        box-shadow: 0 1px 2px rgba(0,0,0,0.03);
    }
    .metric-value {
        font-size: 1.75rem;
        font-weight: 700;
        color: #1e3a8a;
    }
    .metric-label {
        font-size: 0.8rem;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        margin-top: 4px;
    }
    .skill-badge {
        display: inline-block;
        background: #ecfdf5;
        color: #065f46;
        padding: 4px 10px;
        border-radius: 6px;
        margin: 3px;
        font-weight: 600;
        font-size: 0.85rem;
        border: 1px solid #a7f3d0;
    }
    .tech-badge {
        display: inline-block;
        background: #eff6ff;
        color: #1e40af;
        padding: 3px 8px;
        border-radius: 4px;
        margin: 2px;
        font-size: 0.8rem;
        font-weight: 500;
        border: 1px solid #bfdbfe;
    }
    .core-badge {
        display: inline-block;
        background: #dbeafe;
        color: #1e40af;
        padding: 3px 9px;
        border-radius: 4px;
        font-weight: 600;
        font-size: 0.75rem;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        border: 1px solid #bfdbfe;
    }
    .easy-badge {
        display: inline-block;
        background: #d1fae5;
        color: #065f46;
        padding: 3px 9px;
        border-radius: 4px;
        font-weight: 600;
        font-size: 0.75rem;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        border: 1px solid #a7f3d0;
    }
    .mode-notice {
        background: #f0f9ff;
        border: 1px solid #bae6fd;
        border-radius: 6px;
        padding: 10px 14px;
        color: #0369a1;
        font-size: 0.9rem;
        margin-bottom: 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def get_default_config() -> Config:
    """Load default config from environment, yaml, or st.secrets."""
    try:
        cfg = load_config()
    except Exception:
        cfg = Config()

    # Fallback to Streamlit secrets if running in cloud (e.g. share.streamlit.io)
    try:
        if hasattr(st, "secrets") and st.secrets:
            if not getattr(cfg.llm, "api_key", None) and "GEMINI_API_KEY" in st.secrets:
                setattr(cfg.llm, "api_key", str(st.secrets["GEMINI_API_KEY"]))
            if not getattr(cfg.llm, "mistral_api_key", None) and "MISTRAL_API_KEY" in st.secrets:
                setattr(cfg.llm, "mistral_api_key", str(st.secrets["MISTRAL_API_KEY"]))
            if "MISTRAL_MODEL" in st.secrets:
                setattr(cfg.llm, "mistral_model", str(st.secrets["MISTRAL_MODEL"]))
            if not getattr(cfg.github, "token", None) and "GITHUB_TOKEN" in st.secrets:
                setattr(cfg.github, "token", str(st.secrets["GITHUB_TOKEN"]))
            if not getattr(cfg.email, "user", None) and "SMTP_USER" in st.secrets:
                setattr(cfg.email, "user", str(st.secrets["SMTP_USER"]))
            if not getattr(cfg.email, "password", None) and "SMTP_PASSWORD" in st.secrets:
                setattr(cfg.email, "password", str(st.secrets["SMTP_PASSWORD"]))
            if not getattr(cfg.email, "notification_email", None) and "NOTIFICATION_EMAIL" in st.secrets:
                setattr(cfg.email, "notification_email", str(st.secrets["NOTIFICATION_EMAIL"]))
    except Exception:
        pass

    return cfg


def run_pipeline(
    cfg: Config,
    include_existing: bool,
    send_email: bool,
    status_container,
    resume_doc: Optional[ResumeDocument] = None,
    resume_source: str = "Upload Resume",
) -> dict:
    """Execute ResumeBuddy pipeline and return generated artifacts."""
    state_mgr = StateManager(cfg.app.state_db_path)
    github_client = GitHubClient(cfg.github)
    llm_provider = get_llm_provider(cfg.llm)
    emailer = Emailer(cfg.email)
    detector = RepositoryDetector(state_mgr)
    update_agent = ResumeUpdateAgent(llm_provider)
    trend_agent = TrendAgent(llm_provider)
    ats_agent = ATSAgent(llm_provider)

    # 1. Obtain Resume Document
    if resume_doc is None:
        status_container.info("Fetching resume from Google Docs...")
        docs_client = GoogleDocsClient(cfg.google_docs)
        resume_doc = docs_client.fetch_resume()
    else:
        status_container.info(f"Using parsed uploaded resume '{resume_doc.title}' ({len(resume_doc.sections)} sections identified)...")

    # 2. Fetch GitHub Repositories
    status_container.info(f"Fetching GitHub repositories for '{cfg.github.username}'...")
    current_repos = github_client.list_repositories()

    # 3. Detect New Repositories
    status_container.info("Comparing repositories against baseline...")
    detection: DetectionResult = detector.detect(current_repos, include_existing=include_existing)

    update_output = ResumeUpdateOutput(projects=[], new_skills=[])
    if detection.has_new_repos:
        status_container.info(f"Enriching and drafting resume bullets for {len(detection.new_repositories)} projects...")
        enriched_repos = [github_client.enrich_repository(r) for r in detection.new_repositories]
        update_output = update_agent.generate_update(
            resume_text=resume_doc.full_text,
            new_repos=enriched_repos,
        )
    else:
        status_container.info("No new repositories found since baseline.")

    # 4. Trend Agent
    status_container.info(f"Researching industry trends for '{cfg.app.target_field}'...")
    skills_text = (
        resume_doc.get_section(cfg.google_docs.skills_heading)
        or resume_doc.get_section("Skills")
        or resume_doc.get_section("Technical Skills")
        or resume_doc.full_text[:400]
    )
    trend_output: TrendResearchOutput = trend_agent.research_trends(
        target_field=cfg.app.target_field,
        current_skills=skills_text,
        newly_added_skills=update_output.new_skills,
    )

    # 5. ATS Agent
    status_container.info("Optimizing resume descriptions for ATS filters...")
    ats_output = ats_agent.optimize_resume_descriptions(
        resume_text=resume_doc.full_text,
        target_field=cfg.app.target_field,
    )

    # 6. Render Email Report
    html_body, text_body = emailer.render_report(
        update_data=update_output,
        trend_data=trend_output,
        ats_data=ats_output,
        target_field=cfg.app.target_field,
    )

    email_sent = False
    if send_email:
        if cfg.email.user and cfg.email.password and cfg.email.notification_email:
            status_container.info(f"Delivering email to '{cfg.email.notification_email}'...")
            subject_status = f"{len(update_output.projects)} New Project(s)" if detection.has_new_repos else "No New Projects"
            subject = f"{cfg.email.subject_prefix} {subject_status} | Trends for {cfg.app.target_field}"
            emailer.send_email(
                subject=subject,
                html_content=html_body,
                text_content=text_body,
                dry_run=False,
            )
            email_sent = True
        elif not cfg.email.notification_email:
            status_container.warning(
                "Email delivery skipped: no recipient email address was provided. "
                "Enter your email in the 'Recipient Email' field in the sidebar."
            )
        else:
            status_container.error(
                "Email delivery failed: SMTP credentials (SMTP_USER / SMTP_PASSWORD) are not "
                "configured on this server instance. Contact the instance owner or add them to "
                "Streamlit secrets. The full report is still available in the 'Email Preview' tab."
            )

    # Record state if new repositories found and not preview
    if detection.has_new_repos and not include_existing:
        state_mgr.record_repositories(detection.new_repositories, is_baseline=False)
    state_mgr.record_run(
        status="SUCCESS",
        new_repos_count=len(detection.new_repositories),
        details=f"Streamlit run. Source: {resume_source}. Email sent: {email_sent}.",
    )

    return {
        "resume_doc": resume_doc,
        "resume_source": resume_source,
        "detection": detection,
        "update_output": update_output,
        "trend_output": trend_output,
        "ats_output": ats_output,
        "html_body": html_body,
        "text_body": text_body,
        "email_sent": email_sent,
        "notification_email": cfg.email.notification_email,
        "llm_provider": llm_provider,
        "target_field": cfg.app.target_field,
    }


def main():
    default_cfg = get_default_config()

    st.markdown('<div class="main-title">🚀 Resume Buddy</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sub-title">Connect your GitHub profile, parse project achievements into bullet points, optimize descriptions for ATS filters, and explore market trends.</div>',
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.header("Configuration")

        # Section 1: Resume Source
        st.subheader("1. Resume Source")
        resume_source = st.radio(
            "Select Resume Input Method",
            options=["Upload Resume (PDF / DOCX)", "Google Docs (via Doc ID)"],
            index=0,
            help="Choose whether to upload a document directly or connect to Google Docs.",
        )

        uploaded_resume_doc: Optional[ResumeDocument] = None
        doc_id = ""
        sa_file_path = default_cfg.google_docs.service_account_file
        sa_inline_json = None

        if resume_source == "Upload Resume (PDF / DOCX)":
            uploaded_file = st.file_uploader(
                "Upload Resume File",
                type=["pdf", "docx", "txt"],
                help="Upload your resume in PDF, Word (.docx), or plain text format.",
            )
            st.caption(
                "Note: Uploaded resumes are read in analysis mode. In-place resume editing "
                "is reserved for Google Docs and will be available in an upcoming update."
            )
            if uploaded_file is not None:
                try:
                    file_bytes = uploaded_file.getvalue()
                    uploaded_resume_doc = parse_resume_file(file_bytes, uploaded_file.name)
                    st.success(f"Loaded '{uploaded_file.name}' ({len(uploaded_resume_doc.sections)} sections detected).")
                except Exception as e:
                    st.error(f"Failed to read resume file: {e}")
        else:
            doc_id = st.text_input(
                "Google Doc ID *",
                value=default_cfg.google_docs.doc_id or "",
                placeholder="1A2B3C4D5E6F7G8H...",
                help="The ID string between /d/ and /edit in your Google Doc URL",
            )
            has_server_creds = Path(default_cfg.google_docs.service_account_file).exists()
            cred_option = st.radio(
                "Service Account Credentials",
                options=["Server credentials.json", "Upload JSON file", "Paste JSON inline"]
                if has_server_creds
                else ["Upload JSON file", "Paste JSON inline"],
                index=0,
            )
            if cred_option == "Upload JSON file":
                creds_upload = st.file_uploader("Upload credentials.json", type=["json"])
                if creds_upload is not None:
                    sa_inline_json = creds_upload.getvalue().decode("utf-8")
            elif cred_option == "Paste JSON inline":
                sa_inline_json = st.text_area(
                    "Paste Service Account JSON",
                    placeholder='{"type": "service_account", ...}',
                    height=120,
                )
            st.caption(
                "Direct in-place editing of your Google Doc will be available in an upcoming update."
            )

        # Section 2: GitHub Profile
        st.subheader("2. GitHub Profile")
        gh_username = st.text_input(
            "GitHub Username *",
            value=default_cfg.github.username or "",
            placeholder="e.g. torvalds",
            help="Your GitHub handle to scan for projects",
        )
        has_server_gh_token = bool(default_cfg.github.token)
        gh_token_input = st.text_input(
            "GitHub Personal Access Token (Optional)",
            value="",
            type="password",
            placeholder="Configured on server (leave blank to use)" if has_server_gh_token else "ghp_...",
            help="Recommended to avoid rate limits or to access private repositories. Leave blank to use server token if configured.",
        )
        if has_server_gh_token:
            st.caption("Securely using server-configured GitHub token by default.")

        # Section 3: Career Role & AI
        st.subheader("3. Career Domain & AI")
        target_field = st.text_input(
            "Target Career Field / Role",
            value=default_cfg.app.target_field or "Full-Stack Software Engineering",
            help="e.g. Full-Stack Software Engineering, Cloud & DevOps, AI/ML Engineering",
        )

        has_server_gemini = bool(getattr(default_cfg.llm, "api_key", ""))
        gemini_api_key_input = st.text_input(
            "Google Gemini API Key" + (" (Primary - Server Configured)" if has_server_gemini else " *"),
            value="",
            type="password",
            placeholder="Configured on server (leave blank to use, or enter override)" if has_server_gemini else "AIzaSy...",
            help="Primary LLM. If configured on server, leave blank to use default key securely, or enter your own key to override.",
        )
        if has_server_gemini:
            st.caption("Default Gemini key is securely configured on the server.")

        has_server_openrouter = bool(getattr(default_cfg.llm, "openrouter_api_key", ""))
        openrouter_api_key_input = st.text_input(
            "OpenRouter API Key (1st Fallback)" + (" (Server Configured)" if has_server_openrouter else " (Recommended)"),
            value="",
            type="password",
            placeholder="Configured on server (leave blank to use, or enter override)" if has_server_openrouter else "sk-or-...",
            help="Free OpenRouter key used as 1st fallback when Gemini fails. Provides access to free Gemini/Llama/Mistral models. Get one at openrouter.ai.",
        )
        if has_server_openrouter:
            st.caption("Default OpenRouter fallback key is securely configured on the server.")
        else:
            st.caption("Recommended: Get a free key at openrouter.ai — used when Gemini rate limits exhaust.")

        has_server_mistral = bool(getattr(default_cfg.llm, "mistral_api_key", ""))
        mistral_api_key_input = st.text_input(
            "Mistral API Key (2nd Fallback)",
            value="",
            type="password",
            placeholder="Configured on server (leave blank to use, or enter override)" if has_server_mistral else "Enter Mistral key for final fallback (Optional)",
            help="Final fallback LLM used when both Gemini and OpenRouter fail. Uses mistral-small-latest.",
        )
        if has_server_mistral:
            st.caption("Default Mistral fallback key is securely configured on the server.")

        # Section 4: Email Delivery
        st.subheader("4. Email Notification (Optional)")
        smtp_configured = bool(default_cfg.email.user and default_cfg.email.password)
        if smtp_configured:
            st.caption("Instance SMTP delivery is configured.")
        else:
            st.caption("Instance SMTP is not configured. Email preview will still be generated in the dashboard.")

        notif_email = st.text_input(
            "Recipient Email",
            value=default_cfg.email.notification_email or "",
            placeholder="developer@example.com",
            help="Email address where the sync report digest will be delivered",
            disabled=not smtp_configured,
        )
        send_email_checkbox = st.checkbox(
            "Send email report upon completion",
            value=smtp_configured,  # auto-check when SMTP is server-configured
            disabled=not smtp_configured,
            help="If checked, sends an email digest via SMTP. If unchecked, previews results in UI only.",
        )
        if smtp_configured and not notif_email.strip():
            st.warning("Enter a recipient email address above, or email will be skipped.")

        # Section 5: Scan Options
        st.subheader("5. Scan Options")
        include_existing = st.checkbox(
            "Scan all existing repos as new",
            value=False,
            help="Forces all existing GitHub repositories to be treated as brand-new projects, ignoring previous baseline history.",
        )

        # Section 6: State Management
        st.subheader("6. Instance & State Management")
        curr_state_mgr = StateManager(default_cfg.app.state_db_path)
        seen_count = len(curr_state_mgr.get_seen_repo_ids())
        st.caption(f"Current Database: `{default_cfg.app.state_db_path}` ({seen_count} tracked repo{'s' if seen_count != 1 else ''})")

        clear_instance_btn = st.button(
            "Reset Tracked State",
            help="Completely reset the SQLite database, removing all baseline repositories and run history.",
            use_container_width=True,
        )

        st.markdown("---")
        run_button = st.button("Run Sync", type="primary", use_container_width=True)

    # Handle Reset State
    if clear_instance_btn:
        curr_state_mgr = StateManager(default_cfg.app.state_db_path)
        curr_state_mgr.reset_state()
        st.session_state["results"] = None
        st.toast("Instance cleared. Database reset to initial state.")
        st.success("Instance reset. All tracked repositories and run history have been cleared.")
        st.rerun()

    # Session State
    if "results" not in st.session_state:
        st.session_state["results"] = None

    # Handle Run
    if run_button:
        errors = []
        if resume_source == "Upload Resume (PDF / DOCX)":
            if uploaded_resume_doc is None:
                errors.append("Please upload your **Resume File** (.pdf, .docx, or .txt).")
        else:
            if not doc_id.strip():
                errors.append("Please enter a **Google Doc ID**.")
            if cred_option != "Server credentials.json" and not sa_inline_json:
                errors.append("Please provide your **Google Service Account credentials**.")

        effective_gh_token = gh_token_input.strip() or (getattr(default_cfg.github, "token", "") or "")
        effective_gemini_key = gemini_api_key_input.strip() or (getattr(default_cfg.llm, "api_key", "") or "")
        effective_openrouter_key = openrouter_api_key_input.strip() or (getattr(default_cfg.llm, "openrouter_api_key", "") or "")
        effective_mistral_key = mistral_api_key_input.strip() or (getattr(default_cfg.llm, "mistral_api_key", "") or "")

        if not gh_username.strip():
            errors.append("Please enter a **GitHub Username**.")
        if not effective_gemini_key and not effective_openrouter_key and not effective_mistral_key:
            errors.append("Please provide a **Google Gemini API Key**, **OpenRouter API Key**, or **Mistral API Key**.")

        if errors:
            for err in errors:
                st.error(err)
            return

        # Prepare configuration — determine primary provider
        if effective_gemini_key:
            primary_provider = "gemini"
        elif effective_openrouter_key:
            primary_provider = "openrouter"
        else:
            primary_provider = "mistral"

        llm_kwargs = {
            "provider": primary_provider,
            "model": getattr(default_cfg.llm, "model", "gemini-3.8-flash") or "gemini-3.8-flash",
            "api_key": effective_gemini_key,
        }
        if effective_openrouter_key:
            llm_kwargs["openrouter_api_key"] = effective_openrouter_key
            llm_kwargs["openrouter_model"] = getattr(default_cfg.llm, "openrouter_model", None) or "google/gemini-2.0-flash-exp:free"
        if effective_mistral_key:
            llm_kwargs["mistral_api_key"] = effective_mistral_key
            llm_kwargs["mistral_model"] = getattr(default_cfg.llm, "mistral_model", "mistral-small-latest") or "mistral-small-latest"
        if effective_gemini_key and (effective_openrouter_key or effective_mistral_key):
            llm_kwargs["fallback_provider"] = "mistral"

        runtime_cfg = Config(
            app=AppConfig(
                name="Resume Buddy",
                target_field=target_field.strip(),
                state_db_path=default_cfg.app.state_db_path,
            ),
            google_docs=GoogleDocsConfig(
                doc_id=doc_id.strip(),
                service_account_file=sa_file_path if (resume_source != "Upload Resume (PDF / DOCX)" and cred_option == "Server credentials.json") else "",
                service_account_json_content=sa_inline_json,
                projects_heading=default_cfg.google_docs.projects_heading,
                skills_heading=default_cfg.google_docs.skills_heading,
            ),
            github=GitHubConfig(
                username=gh_username.strip(),
                token=effective_gh_token,
                skip_forks=True,
                skip_archived=True,
                max_repos_to_scan=50,
            ),
            llm=LLMConfig(**llm_kwargs),
            email=SMTPConfig(
                host=default_cfg.email.host,
                port=default_cfg.email.port,
                user=default_cfg.email.user,
                password=default_cfg.email.password,
                notification_email=notif_email.strip(),
            ),
        )

        status_box = st.empty()
        with st.spinner("Processing analysis..."):
            try:
                res = run_pipeline(
                    cfg=runtime_cfg,
                    include_existing=include_existing,
                    send_email=send_email_checkbox,
                    status_container=status_box,
                    resume_doc=uploaded_resume_doc,
                    resume_source=resume_source,
                )
                st.session_state["results"] = res
                status_box.success("Sync completed successfully.")
            except Exception as e:
                status_box.error(f"Execution failed: {e}")
                st.exception(e)
                return

    # Render Dashboard
    results = st.session_state.get("results")
    if results:
        update_data: ResumeUpdateOutput = results["update_output"]
        trend_data: TrendResearchOutput = results["trend_output"]
        ats_data: Optional[ATSOptimizationOutput] = results.get("ats_output")
        detection: DetectionResult = results["detection"]
        email_sent = results["email_sent"]
        source_mode = results.get("resume_source", "Upload Resume")

        if source_mode == "Upload Resume (PDF / DOCX)":
            st.markdown(
                '<div class="mode-notice"><strong>Document Mode:</strong> Uploaded Resume (Read-Only Analysis). '
                'Direct in-place document editing is reserved for Google Docs and will be available in a future update. '
                'You can copy the generated bullets and ATS descriptions below directly into your resume document.</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="mode-notice"><strong>Document Mode:</strong> Google Docs. '
                'In-place document write-back will be enabled in an upcoming release.</div>',
                unsafe_allow_html=True,
            )

        # KPI Metrics
        col1, col2, col3, col4, col5, col6 = st.columns(6)
        with col1:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{len(detection.new_repositories)}</div>
                    <div class="metric-label">New Projects Found</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col2:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{len(update_data.new_skills)}</div>
                    <div class="metric-label">New Skills Extracted</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col3:
            ats_val = f"{ats_data.overall_ats_score}/100" if ats_data else "N/A"
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value" style="color: #059669;">{ats_val}</div>
                    <div class="metric-label">ATS Score</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col4:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{len(trend_data.trends)}</div>
                    <div class="metric-label">Industry Trends</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col5:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{len(trend_data.recommended_projects)}</div>
                    <div class="metric-label">Recommended Builds</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col6:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{"Sent" if email_sent else "Preview"}</div>
                    <div class="metric-label">Email Status</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("<br>", unsafe_allow_html=True)

        tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
            "Projects & Bullets",
            "Extracted Skills",
            "ATS Descriptions",
            "Industry Trends",
            "Recommended Projects",
            "Domain Ideas",
            "Email Preview",
        ])

        with tab1:
            if update_data.projects:
                for proj in update_data.projects:
                    with st.expander(proj.project_name, expanded=True):
                        if proj.repo_url:
                            st.markdown(f"**Repository**: [{proj.repo_url}]({proj.repo_url})")

                        st.markdown("**Drafted Resume Bullets (Google XYZ formula):**")
                        bullet_text = ""
                        for b in proj.bullets:
                            st.markdown(f"- {b}")
                            bullet_text += f"- {b}\n"

                        st.code(bullet_text.strip(), language="markdown")

                        if proj.technologies_used:
                            st.markdown("**Technologies Used:**")
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in proj.technologies_used])
                            st.markdown(tech_badges, unsafe_allow_html=True)
            else:
                st.info("No new projects discovered since your baseline. Your resume is up to date.")

        with tab2:
            st.subheader("Newly Demonstrated Skills")
            st.write("Skills extracted from your newly scanned repositories:")
            if update_data.new_skills:
                badges = "".join([f'<span class="skill-badge">+ {s}</span>' for s in update_data.new_skills])
                st.markdown(badges, unsafe_allow_html=True)
                st.markdown("<br>", unsafe_allow_html=True)
                st.text_area(
                    "Comma-separated list (ready to copy):",
                    value=", ".join(update_data.new_skills),
                    height=70,
                )
            else:
                st.info("No new skills identified in this run.")

        with tab3:
            st.subheader("ATS-Optimized Resume Descriptions")
            st.write(
                "Transform existing resume descriptions into keyword-aligned, action-oriented, "
                "quantified bullet points designed for Applicant Tracking Systems (ATS)."
            )

            if ats_data and ats_data.optimized_bullets:
                mcol1, mcol2 = st.columns([1, 2])
                with mcol1:
                    score = ats_data.overall_ats_score
                    score_color = "#10b981" if score >= 80 else ("#f59e0b" if score >= 60 else "#ef4444")
                    st.markdown(
                        f"""
                        <div class="metric-card" style="border-left: 4px solid {score_color};">
                            <div class="metric-value" style="color: {score_color};">{score} / 100</div>
                            <div class="metric-label">Estimated ATS Compatibility Score</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with mcol2:
                    if ats_data.top_recommended_keywords:
                        st.markdown("**High-Value ATS Keywords:**")
                        kw_badges = "".join([f'<span class="skill-badge">{k}</span>' for k in ats_data.top_recommended_keywords])
                        st.markdown(kw_badges, unsafe_allow_html=True)
                    if ats_data.formatting_recommendations:
                        with st.expander("ATS Formatting Recommendations"):
                            for tip in ats_data.formatting_recommendations:
                                st.markdown(f"- {tip}")

                st.markdown("---")
                st.markdown("### Rewritten Resume Bullets (Google XYZ Formula)")

                for i, bullet in enumerate(ats_data.optimized_bullets, 1):
                    with st.expander(f"Bullet {i}: [{bullet.action_verb}] {bullet.ats_optimized_description[:65]}...", expanded=True):
                        st.markdown("**Original Description:**")
                        st.info(f'"{bullet.original_description}"')

                        st.markdown("**ATS-Optimized Version:**")
                        st.code(bullet.ats_optimized_description, language="markdown")

                        st.markdown(f"**ATS Rationale:** {bullet.ats_impact_rationale}")

                        if bullet.keywords_matched:
                            st.markdown("**Keywords Highlighted:**")
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in bullet.keywords_matched])
                            st.markdown(tech_badges, unsafe_allow_html=True)
            else:
                st.info("No existing resume descriptions extracted for ATS optimization. Test a description below.")

            st.markdown("---")
            st.subheader("Live ATS Bullet Rewriter (Interactive Sandbox)")
            st.write("Paste a project or experience bullet point below to generate an ATS-optimized rewrite:")

            custom_bullet_input = st.text_area(
                "Resume Bullet or Project Description",
                placeholder="e.g. Worked on the backend API using Python and improved query performance for users.",
                key="custom_ats_input",
                height=90,
            )
            if st.button("Optimize Bullet for ATS", key="btn_opt_single"):
                if custom_bullet_input.strip():
                    with st.spinner("Rewriting bullet with ATS rules..."):
                        try:
                            live_ats_agent = ATSAgent(results["llm_provider"])
                            single_res = live_ats_agent.optimize_single_description(
                                description=custom_bullet_input,
                                target_field=results.get("target_field", "Software Engineering"),
                            )
                            st.success("Optimized bullet generated.")
                            st.markdown(f"**Action Verb:** `{single_res.action_verb}`")
                            st.code(single_res.ats_optimized_description, language="markdown")
                            st.markdown(f"**ATS Impact Rationale:** {single_res.ats_impact_rationale}")
                            if single_res.keywords_matched:
                                kw_html = "".join([f'<span class="tech-badge">{k}</span>' for k in single_res.keywords_matched])
                                st.markdown(f"**Keywords Injected:** {kw_html}", unsafe_allow_html=True)
                        except Exception as e:
                            st.error(f"Failed to optimize bullet: {e}")
                else:
                    st.warning("Please enter a bullet point or description to optimize.")

        with tab4:
            st.subheader(f"Current Industry Trends ({trend_data.field})")
            if trend_data.trends:
                for trend in trend_data.trends:
                    with st.container():
                        st.markdown(f"### {trend.trend_title}")
                        st.write(trend.description)
                        st.markdown(f"**Relevance to field:** {trend.relevance_to_field}")
                        if trend.key_technologies:
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in trend.key_technologies])
                            st.markdown(tech_badges, unsafe_allow_html=True)
                        st.divider()
            else:
                st.info("No trends retrieved.")

        with tab5:
            st.subheader("Recommended Portfolio Projects (2 Core + 1 Easy)")
            st.write("Suggested builds based on current industry demand:")
            if trend_data.recommended_projects:
                for proj in trend_data.recommended_projects:
                    is_easy = proj.difficulty.strip().lower() == "easy"
                    badge_class = "easy-badge" if is_easy else "core-badge"
                    badge_label = f"Quick / Easy Project ({proj.estimated_time})" if is_easy else f"Core Portfolio Project ({proj.estimated_time})"

                    with st.expander(f"{proj.title} [{proj.difficulty}]", expanded=True):
                        st.markdown(f'<span class="{badge_class}">{badge_label}</span>', unsafe_allow_html=True)
                        st.markdown(f"**Description:** {proj.description}")
                        st.markdown(f"**Why it strengthens your resume:** {proj.why_it_helps_resume}")
                        if proj.technologies_to_use:
                            st.markdown("**Recommended Technologies:**")
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in proj.technologies_used if hasattr(proj, "technologies_used") and proj.technologies_used] if False else [f'<span class="tech-badge">{t}</span>' for t in proj.technologies_to_use])
                            st.markdown("".join(tech_badges), unsafe_allow_html=True)
            else:
                st.info("No project recommendations available.")

        with tab6:
            st.subheader("Recommended Domains to Explore")
            if trend_data.suggested_domains:
                for domain in trend_data.suggested_domains:
                    with st.container():
                        st.markdown(f"### {domain.domain_name}")
                        st.write(domain.why_worth_exploring)
                        if domain.suggested_project_ideas:
                            st.markdown("**Suggested Project Ideas:**")
                            for idea in domain.suggested_project_ideas:
                                st.markdown(f"- {idea}")
                        if domain.recommended_learning_resources:
                            st.markdown("**Recommended Learning:**")
                            for r in domain.recommended_learning_resources:
                                st.markdown(f"- {r}")
                        st.divider()
            else:
                st.info("No domain suggestions available.")

        with tab7:
            st.subheader("Email Digest Preview")
            if email_sent:
                notif_dest = results.get("notification_email") or "your notification email"
                st.success(f"Email digest sent to **{notif_dest}**.")

            sub_tab1, sub_tab2 = st.tabs(["HTML Preview", "Plain Text"])
            with sub_tab1:
                components.html(results["html_body"], height=700, scrolling=True)
            with sub_tab2:
                st.text_area("Plain Text Format", value=results["text_body"], height=500)
    else:
        st.info("Configure your profile in the sidebar and click 'Run Sync' to analyze your projects and resume.")

        col_a, col_b, col_c = st.columns(3)
        with col_a:
            st.markdown(
                """
                ### 1. Connect
                Provide your GitHub username and select your resume input (upload a PDF/DOCX or link a Google Doc).
                """
            )
        with col_b:
            st.markdown(
                """
                ### 2. Analyze
                The Update Agent detects new repository commits and drafts Google XYZ-style bullet points. The ATS Agent evaluates existing bullets.
                """
            )
        with col_c:
            st.markdown(
                """
                ### 3. Grow
                The Trend Agent analyzes current market demands in your target field and proposes 2 core and 1 easy portfolio project.
                """
            )


if __name__ == "__main__":
    main()
