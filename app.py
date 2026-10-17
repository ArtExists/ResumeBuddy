"""Streamlit Web Application for Resume Buddy.

Allows users to input their GitHub username, Google Doc ID, Target Field,
credentials, and notification email, and interactively view drafted resume
bullet points, newly extracted skills, and industry trends.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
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
from resume_buddy.state import StateManager

# Set up clean logging
logger = logging.getLogger("resume_buddy_app")

# Page Configuration
st.set_page_config(
    page_title="Resume Buddy",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom Styling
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
        color: #64748b;
        font-size: 1.05rem;
        margin-bottom: 1.5rem;
    }
    /* Metric Cards */
    .metric-card {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 16px;
        text-align: center;
        box-shadow: 0 1px 3px rgba(0,0,0,0.05);
    }
    .metric-value {
        font-size: 1.8rem;
        font-weight: 700;
        color: #1e3a8a;
    }
    .metric-label {
        font-size: 0.85rem;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    /* Badges */
    .skill-badge {
        display: inline-block;
        background: #ecfdf5;
        color: #065f46;
        padding: 4px 10px;
        border-radius: 6px;
        margin: 4px;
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
        padding: 4px 10px;
        border-radius: 9999px;
        font-weight: 700;
        font-size: 0.75rem;
        letter-spacing: 0.5px;
        text-transform: uppercase;
        border: 1px solid #bfdbfe;
        margin-bottom: 8px;
    }
    .easy-badge {
        display: inline-block;
        background: #d1fae5;
        color: #065f46;
        padding: 4px 10px;
        border-radius: 9999px;
        font-weight: 700;
        font-size: 0.75rem;
        letter-spacing: 0.5px;
        text-transform: uppercase;
        border: 1px solid #a7f3d0;
        margin-bottom: 8px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def get_default_config() -> Config:
    """Load default config from .env and config.yaml if present."""
    try:
        return load_config()
    except Exception:
        return Config()


def run_pipeline(
    cfg: Config,
    include_existing: bool,
    send_email: bool,
    status_container,
) -> dict:
    """Execute Resume Buddy pipeline and return generated artifacts."""
    state_mgr = StateManager(cfg.app.state_db_path)
    docs_client = GoogleDocsClient(cfg.google_docs)
    github_client = GitHubClient(cfg.github)
    llm_provider = get_llm_provider(cfg.llm)
    emailer = Emailer(cfg.email)
    detector = RepositoryDetector(state_mgr)
    update_agent = ResumeUpdateAgent(llm_provider)
    trend_agent = TrendAgent(llm_provider)
    ats_agent = ATSAgent(llm_provider)

    # 1. Fetch Google Doc Resume
    status_container.info("📄 Step 1/6: Fetching resume from Google Docs...")
    resume_doc: ResumeDocument = docs_client.fetch_resume()

    # 2. Fetch GitHub Repositories
    status_container.info(f"🔍 Step 2/6: Fetching GitHub repositories for '{cfg.github.username}'...")
    current_repos = github_client.list_repositories()

    # 3. Diff Repositories
    status_container.info("⚖️ Step 3/6: Comparing repositories against stored baseline...")
    detection: DetectionResult = detector.detect(current_repos, include_existing=include_existing)

    update_output = ResumeUpdateOutput(projects=[], new_skills=[])
    if detection.has_new_repos:
        status_container.info(f"✨ Step 4/6: Enriching and drafting resume bullets for {len(detection.new_repositories)} projects...")
        enriched_repos = [github_client.enrich_repository(r) for r in detection.new_repositories]
        update_output = update_agent.generate_update(
            resume_text=resume_doc.full_text,
            new_repos=enriched_repos,
        )
    else:
        status_container.info("Step 4/6: No new repositories found since baseline.")

    # 4. Trend Agent
    status_container.info(f"📈 Step 5/6: Researching trends for '{cfg.app.target_field}'...")
    skills_text = resume_doc.get_section(cfg.google_docs.skills_heading) or resume_doc.full_text[:400]
    trend_output: TrendResearchOutput = trend_agent.research_trends(
        target_field=cfg.app.target_field,
        current_skills=skills_text,
        newly_added_skills=update_output.new_skills,
    )

    # 5. ATS Agent (Optimize existing resume descriptions)
    status_container.info(f"📄 Step 6/6: Optimizing resume descriptions for ATS algorithms...")
    ats_output = ats_agent.optimize_resume_descriptions(
        resume_text=resume_doc.full_text,
        target_field=cfg.app.target_field,
    )

    # 6. Render Email
    html_body, text_body = emailer.render_report(
        update_data=update_output,
        trend_data=trend_output,
        ats_data=ats_output,
        target_field=cfg.app.target_field,
    )

    # Optional Send Email
    email_sent = False
    if send_email and cfg.email.user and cfg.email.password and cfg.email.notification_email:
        status_container.info(f"📧 Delivering email to '{cfg.email.notification_email}'...")
        subject_status = f"{len(update_output.projects)} New Project(s)" if detection.has_new_repos else "No New Projects"
        subject = f"{cfg.email.subject_prefix} {subject_status} | Trends for {cfg.app.target_field}"
        emailer.send_email(
            subject=subject,
            html_content=html_body,
            text_content=text_body,
            dry_run=False,
        )
        email_sent = True

    # Save state if repos were found and not a temporary preview
    if detection.has_new_repos and not include_existing:
        state_mgr.record_repositories(detection.new_repositories, is_baseline=False)
    state_mgr.record_run(
        status="SUCCESS",
        new_repos_count=len(detection.new_repositories),
        details=f"Streamlit run. Email sent: {email_sent}.",
    )

    return {
        "resume_doc": resume_doc,
        "detection": detection,
        "update_output": update_output,
        "trend_output": trend_output,
        "ats_output": ats_output,
        "html_body": html_body,
        "text_body": text_body,
        "email_sent": email_sent,
        "llm_provider": llm_provider,
        "target_field": cfg.app.target_field,
    }


def main():
    default_cfg = get_default_config()

    st.markdown('<div class="main-title">🚀 Resume Buddy</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sub-title">Automate GitHub-to-Resume additions and receive tailored AI industry trend analysis.</div>',
        unsafe_allow_html=True,
    )

    # Sidebar: User Inputs
    with st.sidebar:
        st.header("⚙️ Configuration")

        st.subheader("1. GitHub Profile")
        gh_username = st.text_input(
            "GitHub Username *",
            value=default_cfg.github.username or "",
            placeholder="e.g. torvalds",
            help="Your GitHub handle to scan for projects",
        )
        gh_token = st.text_input(
            "GitHub Personal Access Token",
            value=default_cfg.github.token or "",
            type="password",
            placeholder="ghp_...",
            help="Required for private repos or higher API rate limits. Scopes: repo, read:user",
        )

        st.subheader("2. Google Doc Resume")
        doc_id = st.text_input(
            "Google Doc ID *",
            value=default_cfg.google_docs.doc_id or "",
            placeholder="1A2B3C4D5E6F7G8H...",
            help="The ID string between /d/ and /edit in your Google Doc URL",
        )

        # Service Account credentials
        has_server_creds = Path(default_cfg.google_docs.service_account_file).exists()
        cred_option = st.radio(
            "Service Account Credentials",
            options=["Server credentials.json", "Upload JSON file", "Paste JSON inline"]
            if has_server_creds
            else ["Upload JSON file", "Paste JSON inline"],
            index=0,
        )

        sa_file_path = default_cfg.google_docs.service_account_file
        sa_inline_json = None

        if cred_option == "Upload JSON file":
            uploaded_file = st.file_uploader("Upload credentials.json", type=["json"])
            if uploaded_file is not None:
                sa_inline_json = uploaded_file.getvalue().decode("utf-8")
        elif cred_option == "Paste JSON inline":
            sa_inline_json = st.text_area(
                "Paste Service Account JSON",
                placeholder='{"type": "service_account", ...}',
                height=120,
            )

        st.subheader("3. Career Domain & AI")
        target_field = st.text_input(
            "Target Career Field / Role",
            value=default_cfg.app.target_field or "Full-Stack Software Engineering",
            help="e.g., Full-Stack Software Engineering, AI/ML Systems, Cloud & DevOps",
        )
        gemini_api_key = st.text_input(
            "Google Gemini API Key",
            value=default_cfg.llm.api_key or "",
            type="password",
            placeholder="AIzaSy...",
            help="Your Gemini API key from Google AI Studio",
        )

        st.subheader("4. Email Notification (Optional)")
        notif_email = st.text_input(
            "Recipient Email",
            value=default_cfg.email.notification_email or "",
            placeholder="your_email@gmail.com",
            help="Email address where the sync report digest will be delivered",
        )
        send_email_checkbox = st.checkbox(
            "Send email upon completion",
            value=False,
            help="If checked, sends an email digest via SMTP. If unchecked, previews results in UI only.",
        )

        st.subheader("5. Scan Options")
        include_existing = st.checkbox(
            "Scan all existing repos as new",
            value=False,
            help="Forces all existing GitHub repositories to be treated as brand-new projects, ignoring previous baseline history.",
        )

        st.subheader("6. Instance & State Management")
        curr_state_mgr = StateManager(default_cfg.app.state_db_path)
        seen_count = len(curr_state_mgr.get_seen_repo_ids())
        st.caption(f"💾 **Current DB Instance**: `{default_cfg.app.state_db_path}` ({seen_count} tracked repo{'s' if seen_count != 1 else ''})")

        clear_instance_btn = st.button(
            "🗑️ Clear Instance / Reset State",
            help="Completely reset the SQLite database, removing all baseline repositories and run history.",
            use_container_width=True,
        )

        st.markdown("---")
        run_button = st.button("🚀 Run Resume Buddy Sync", type="primary", use_container_width=True)

    # Session state initialization
    if "results" not in st.session_state:
        st.session_state["results"] = None

    # Handle Clear Instance
    if clear_instance_btn:
        curr_state_mgr = StateManager(default_cfg.app.state_db_path)
        curr_state_mgr.reset_state()
        st.session_state["results"] = None
        st.toast("Instance cleared! Database reset to initial state.", icon="🗑️")
        st.success("✅ Instance reset! All tracked repositories and run history have been completely cleared.")
        st.rerun()

    # Handle Run
    if run_button:
        # Validations
        errors = []
        if not gh_username.strip():
            errors.append("Please enter a **GitHub Username**.")
        if not doc_id.strip():
            errors.append("Please enter a **Google Doc ID**.")
        if cred_option != "Server credentials.json" and not sa_inline_json:
            errors.append("Please provide your **Google Service Account credentials** (file or inline JSON).")
        if not gemini_api_key.strip():
            errors.append("Please provide a **Google Gemini API Key**.")

        if errors:
            for err in errors:
                st.error(err)
            return

        # Build Config
        runtime_cfg = Config(
            app=AppConfig(
                name="Resume Buddy",
                target_field=target_field.strip(),
                state_db_path="resume_buddy.db",
            ),
            google_docs=GoogleDocsConfig(
                doc_id=doc_id.strip(),
                service_account_file=sa_file_path if cred_option == "Server credentials.json" else "",
                service_account_json_content=sa_inline_json,
                projects_heading=default_cfg.google_docs.projects_heading,
                skills_heading=default_cfg.google_docs.skills_heading,
            ),
            github=GitHubConfig(
                username=gh_username.strip(),
                token=gh_token.strip(),
                skip_forks=True,
                skip_archived=True,
                max_repos_to_scan=50,
            ),
            llm=LLMConfig(
                provider="gemini",
                model="gemini-3.8-flash",
                api_key=gemini_api_key.strip(),
            ),
            email=SMTPConfig(
                host=default_cfg.email.host,
                port=default_cfg.email.port,
                user=default_cfg.email.user,
                password=default_cfg.email.password,
                notification_email=notif_email.strip(),
            ),
        )

        status_box = st.empty()
        with st.spinner("Processing Resume Buddy sync..."):
            try:
                res = run_pipeline(
                    cfg=runtime_cfg,
                    include_existing=include_existing,
                    send_email=send_email_checkbox,
                    status_container=status_box,
                )
                st.session_state["results"] = res
                status_box.success("🎉 Sync completed successfully!")
            except Exception as e:
                status_box.error(f"❌ Execution failed: {e}")
                st.exception(e)
                return

    # Render Results Dashboard if available
    results = st.session_state.get("results")
    if results:
        update_data: ResumeUpdateOutput = results["update_output"]
        trend_data: TrendResearchOutput = results["trend_output"]
        ats_data: Optional[ATSOptimizationOutput] = results.get("ats_output")
        detection: DetectionResult = results["detection"]
        email_sent = results["email_sent"]

        # KPI Summary Cards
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
            ats_score_val = f"{ats_data.overall_ats_score}/100" if ats_data else "N/A"
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value" style="color: #059669;">{ats_score_val}</div>
                    <div class="metric-label">ATS Compatibility</div>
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
                    <div class="metric-label">Next Builds (2+1)</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col6:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-value">{"Sent ✅" if email_sent else "Preview 👁️"}</div>
                    <div class="metric-label">Email Status</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("<br>", unsafe_allow_html=True)

        # Tabs for categorized views
        tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
            "📦 New Projects & Bullets",
            "💡 Extracted Skills",
            "📄 ATS Descriptions",
            "📈 Industry Trends",
            "🎯 Recommended Projects (2 Core + 1 Easy)",
            "🔭 Domain Ideas",
            "📧 Email Preview",
        ])

        with tab1:
            if update_data.projects:
                for proj in update_data.projects:
                    with st.expander(f"📁 {proj.project_name}", expanded=True):
                        if proj.repo_url:
                            st.markdown(f"🔗 **Repository**: [{proj.repo_url}]({proj.repo_url})")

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
                st.info("No new projects discovered since your baseline. Your resume is up to date!")

        with tab2:
            st.subheader("💡 Newly Demonstrated Skills")
            st.write("These skills were extracted from your newly scanned repositories and can be inserted into your resume's Skills section:")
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
            st.subheader("📄 ATS-Optimized Resume Descriptions")
            st.write(
                "Transform existing resume descriptions into keyword-dense, action-oriented, "
                "quantified bullet points built to pass **Applicant Tracking Systems (ATS)** algorithms."
            )

            if ats_data and ats_data.optimized_bullets:
                mcol1, mcol2 = st.columns([1, 2])
                with mcol1:
                    score = ats_data.overall_ats_score
                    score_color = "#10b981" if score >= 80 else ("#f59e0b" if score >= 60 else "#ef4444")
                    st.markdown(
                        f"""
                        <div class="metric-card" style="border-left: 5px solid {score_color};">
                            <div class="metric-value" style="color: {score_color};">{score} / 100</div>
                            <div class="metric-label">Estimated ATS Compatibility Score</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with mcol2:
                    if ats_data.top_recommended_keywords:
                        st.markdown("**💡 High-Value ATS Keywords to Include in Your Resume:**")
                        kw_badges = "".join([f'<span class="skill-badge">{k}</span>' for k in ats_data.top_recommended_keywords])
                        st.markdown(kw_badges, unsafe_allow_html=True)
                    if ats_data.formatting_recommendations:
                        with st.expander("📋 ATS Formatting & Readability Guidelines"):
                            for tip in ats_data.formatting_recommendations:
                                st.markdown(f"- {tip}")

                st.markdown("---")
                st.markdown("### 🔄 Rewritten Resume Bullets (Google XYZ Formula)")

                for i, bullet in enumerate(ats_data.optimized_bullets, 1):
                    with st.expander(f"✨ Bullet {i}: [{bullet.action_verb}] {bullet.ats_optimized_description[:60]}...", expanded=True):
                        st.markdown("**Original Description (From Resume):**")
                        st.info(f'"{bullet.original_description}"')

                        st.markdown("**ATS-Optimized Version (Ready to copy):**")
                        st.code(bullet.ats_optimized_description, language="markdown")

                        st.markdown(f"**ATS Impact Rationale:** {bullet.ats_impact_rationale}")

                        if bullet.keywords_matched:
                            st.markdown("**Keywords Highlighted / Injected:**")
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in bullet.keywords_matched])
                            st.markdown(tech_badges, unsafe_allow_html=True)
            else:
                st.info("No existing resume descriptions extracted for ATS optimization. Paste a description below to test!")

            st.markdown("---")
            # Interactive Sandbox: Live Bullet Optimizer
            st.subheader("⚡ Live ATS Bullet Rewriter (Interactive Sandbox)")
            st.write("Paste *any* project or work experience bullet point below to generate an ATS-optimized rewrite on the fly:")

            custom_bullet_input = st.text_area(
                "Resume Bullet or Project Description",
                placeholder="e.g. Worked on the backend API using Python and improved query performance for users.",
                key="custom_ats_input",
                height=90,
            )
            if st.button("🚀 Optimize Bullet for ATS", key="btn_opt_single"):
                if custom_bullet_input.strip():
                    with st.spinner("Rewriting bullet with ATS algorithm rules..."):
                        try:
                            live_ats_agent = ATSAgent(results["llm_provider"])
                            single_res = live_ats_agent.optimize_single_description(
                                description=custom_bullet_input,
                                target_field=results.get("target_field", "Software Engineering"),
                            )
                            st.success("✅ Optimized Bullet Generated!")
                            st.markdown(f"**Action Verb:** `{single_res.action_verb}`")
                            st.code(single_res.ats_optimized_description, language="markdown")
                            st.markdown(f"**Why it scores higher:** {single_res.ats_impact_rationale}")
                            if single_res.keywords_matched:
                                kw_html = "".join([f'<span class="tech-badge">{k}</span>' for k in single_res.keywords_matched])
                                st.markdown(f"**Keywords Injected:** {kw_html}", unsafe_allow_html=True)
                        except Exception as e:
                            st.error(f"Failed to optimize bullet: {e}")
                else:
                    st.warning("Please enter a bullet point or description to optimize.")

        with tab4:
            st.subheader(f"📈 Current Industry Trends ({trend_data.field})")
            if trend_data.trends:
                for trend in trend_data.trends:
                    with st.container():
                        st.markdown(f"### 🔹 {trend.trend_title}")
                        st.write(trend.description)
                        st.markdown(f"**Why it matters for you:** {trend.relevance_to_field}")
                        if trend.key_technologies:
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in trend.key_technologies])
                            st.markdown(tech_badges, unsafe_allow_html=True)
                        st.divider()
            else:
                st.info("No trends retrieved.")

        with tab5:
            st.subheader("🎯 High-Impact Portfolio Recommendations")
            st.write("Based on market demand in your field, here are **2 core portfolio projects** (deep engineering, 1-2 weeks) and **1 easy project** (quick turnaround weekend build, 1-2 days) designed to strengthen your resume:")
            if trend_data.recommended_projects:
                for proj in trend_data.recommended_projects:
                    is_easy = proj.difficulty.strip().lower() == "easy"
                    badge_class = "easy-badge" if is_easy else "core-badge"
                    badge_label = f"⚡ Quick / Easy Project ({proj.estimated_time})" if is_easy else f"🎯 Core Portfolio Project ({proj.estimated_time})"

                    with st.expander(f"{'⚡' if is_easy else '🎯'} {proj.title} [{proj.difficulty}]", expanded=True):
                        st.markdown(f'<span class="{badge_class}">{badge_label}</span>', unsafe_allow_html=True)
                        st.markdown(f"**Description:** {proj.description}")
                        st.markdown(f"**Why recruiters value this:** {proj.why_it_helps_resume}")
                        if proj.technologies_to_use:
                            st.markdown("**Recommended Technologies:**")
                            tech_badges = "".join([f'<span class="tech-badge">{t}</span>' for t in proj.technologies_to_use])
                            st.markdown(tech_badges, unsafe_allow_html=True)
            else:
                st.info("No project recommendations available.")

        with tab6:
            st.subheader("🔭 Recommended Domains to Explore")
            if trend_data.suggested_domains:
                for domain in trend_data.suggested_domains:
                    with st.container():
                        st.markdown(f"### 🌐 {domain.domain_name}")
                        st.write(domain.why_worth_exploring)
                        if domain.suggested_project_ideas:
                            st.markdown("**Suggested Project Ideas to Build:**")
                            for idea in domain.suggested_project_ideas:
                                st.markdown(f"- 💡 {idea}")
                        if domain.recommended_learning_resources:
                            st.markdown("**Recommended Learning:**")
                            for r in domain.recommended_learning_resources:
                                st.markdown(f"- 📚 {r}")
                        st.divider()
            else:
                st.info("No domain suggestions available.")

        with tab7:
            st.subheader("📧 Email Digest Preview")
            if email_sent:
                st.success(f"✅ An email digest was sent to **{runtime_cfg.email.notification_email}**!")

            sub_tab1, sub_tab2 = st.tabs(["HTML Preview", "Plain Text"])
            with sub_tab1:
                components.html(results["html_body"], height=700, scrolling=True)
            with sub_tab2:
                st.text_area("Plain Text Format", value=results["text_body"], height=500)
    else:
        # Friendly initial onboarding view
        st.info("👈 Enter your details in the sidebar and click **'Run Resume Buddy Sync'** to analyze your projects!")

        col_a, col_b, col_c = st.columns(3)
        with col_a:
            st.markdown(
                """
                ### 1. Connect
                Enter your **GitHub username** and **Google Doc Resume ID**. Provide service account credentials with viewer access.
                """
            )
        with col_b:
            st.markdown(
                """
                ### 2. Analyze
                The **Update Agent** discovers newly pushed repositories and automatically formats Google XYZ-formula resume bullet points.
                """
            )
        with col_c:
            st.markdown(
                """
                ### 3. Grow
                The **Trend Agent** evaluates high-demand industry trends and suggests high-impact portfolio projects to build next.
                """
            )


if __name__ == "__main__":
    main()
