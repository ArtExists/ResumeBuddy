# ResumeBuddy

ResumeBuddy is an assistant that bridges ongoing software development on GitHub with your resume and career trajectory. It:
1. **Reads your resume** from an uploaded PDF/DOCX file or a Google Doc.
2. **Inspects your GitHub account** for repositories it has not seen before.
3. **Drafts impactful resume bullet points and new skills** using an LLM Update Agent (following Google's XYZ formula: *"Accomplished [X] as measured by [Y], by doing [Z]"*).
4. **Researches industry trends and recommends projects** (2 core architecture builds + 1 easy weekend project).
5. **Optimizes existing resume descriptions for ATS algorithms**, highlighting strong action verbs, quantifiable metrics, and missing keywords.
6. **Delivers a clean report digest** via SMTP email or interactively in the web dashboard.

---

## Architecture Principles

- **Deterministic Core**: Resume parsing, GitHub scanning, repository diff detection, state tracking, and email rendering are pure Python.
- **LLM Exclusivity**: LLMs are used exclusively for semantic drafting and analysis tasks (`update_agent.py`, `trend_agent.py`, and `ats_agent.py`).
- **Strict Pydantic Validation**: All LLM outputs are validated against Pydantic models with automated retry on schema/JSON parse failures.
- **Additive Only**: The update agent drafts additions only; it never rewrites or deletes existing resume content.
- **State Management**: Uses SQLite (`sqlite3`) to track seen repository IDs and run history. On first run, it establishes a baseline without treating existing repositories as new (unless `--include-existing` is supplied).
- **Security**: Credentials and tokens are masked in summaries and logs.

---

## Project Structure

```text
ResumeBuddy/
├── config.yaml                     # Application settings and section headings
├── .env.example                    # Template for secrets and credentials
├── pyproject.toml                  # Project metadata, dependencies, and CLI script
├── app.py                          # Streamlit web interface with file upload and Google Docs support
├── templates/
│   ├── email.html                  # HTML report template
│   ├── email.txt                   # Plain-text report fallback
│   ├── error_email.html            # Alert template for pipeline errors
│   └── error_email.txt             # Plain-text error alert fallback
├── resume_buddy/
│   ├── __init__.py
│   ├── config.py                   # Type-safe loader merging .env and config.yaml
│   ├── resume_parser.py            # PDF, DOCX, and TXT resume extractor
│   ├── docs_client.py              # Google Docs API client with heading parser
│   ├── github_client.py            # GitHub API client (repos, README, languages)
│   ├── state.py                    # SQLite persistence (seen_repositories, run_history)
│   ├── detector.py                 # Pure-code diff engine and baseline detector
│   ├── emailer.py                  # SMTP delivery with STARTTLS and Jinja2 rendering
│   ├── main.py                     # Orchestrator with error alert hooks
│   ├── cli.py                      # CLI commands (run, --dry-run, test-email, reset-state, summary)
│   └── agents/
│       ├── __init__.py
│       ├── llm.py                  # LLMProvider interface and Gemini implementation
│       ├── update_agent.py         # Drafts XYZ bullets and new skills in strict JSON
│       ├── trend_agent.py          # Researches field trends and domain ideas in strict JSON
│       └── ats_agent.py            # Optimizes resume descriptions for ATS filters
├── tests/                          # 70+ unit and integration tests
├── .github/
│   └── workflows/
│       └── weekly_sync.yml         # GitHub Actions scheduled workflow
└── README.md
```

---

## Web Application (Streamlit)

For public deployments or quick local use, launch the interactive web dashboard:

```bash
streamlit run app.py
```

### Resume Input Options:
- **Upload Resume (PDF / DOCX)**:
  Upload your resume directly (`.pdf`, `.docx`, or `.txt`). This mode does **not** require any Google Cloud setup or service account credentials, making it ideal for public users.
  *Note: Uploaded documents are analyzed in read-only mode. In-place document editing is reserved for Google Docs and will be available in a future update.*
- **Google Docs (via Doc ID)**:
  Connect to Google Docs using a Document ID and Service Account credentials. In-place resume write-back will be enabled for Google Docs in an upcoming release.

### Key Web Features:
- **Interactive Inputs**: GitHub username, personal access token (optional), Gemini API key, and target field.
- **Copyable Resume Bullets**: Formatted according to the Google XYZ formula.
- **ATS Resume Optimizer**: Scores descriptions (0-100), injects keywords, and provides an interactive live rewriting sandbox.
- **Portfolio Recommendations**: Generates 2 core in-depth architecture projects and 1 quick weekend project aligned with industry trends.
- **Email Digest Preview**: View rendered HTML and plain-text reports directly in the dashboard before sending.
- **Instance Management**: One-click database reset to clear baseline state.

---

## Configuration

### 1. Environment Variables (`.env`)

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Set your configuration:

```env
# GitHub Configuration
GITHUB_USERNAME=your_github_username
GITHUB_TOKEN=ghp_your_github_personal_access_token

# Google Docs Configuration (Optional if uploading resumes directly)
GOOGLE_DOC_ID=your_google_doc_id
GOOGLE_SERVICE_ACCOUNT_JSON=credentials.json

# LLM Configuration
GEMINI_API_KEY=AIzaSy_your_gemini_api_key

# Email (SMTP) Configuration (Optional)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your_email@gmail.com
SMTP_PASSWORD=your_gmail_16_char_app_password
NOTIFICATION_EMAIL=your_inbox@gmail.com
```

### 2. Application Settings (`config.yaml`)

```yaml
app:
  name: "Resume Buddy"
  target_field: "Full-Stack Software Engineering"
  state_db_path: "resume_buddy.db"

google_docs:
  headings:
    projects: "Projects"
    skills: "Skills"

github:
  skip_forks: true
  skip_archived: true
  max_repos_to_scan: 50

llm:
  provider: "gemini"
  model: "gemini-3.8-flash"
  max_retries: 2
  retry_delay_seconds: 2.0

email:
  subject_prefix: "[Resume Buddy]"
  send_error_notifications: true
```

---

## CLI Usage

### 1. Verify Email Setup
```bash
python -m resume_buddy.cli test-email
```

### 2. Dry-Run Mode (Preview without sending email)
```bash
python -m resume_buddy.cli run --dry-run
```

### 3. Live Sync Run
```bash
python -m resume_buddy.cli run
```
*To force all existing repositories to be treated as new:*
```bash
python -m resume_buddy.cli run --include-existing
```

### 4. State Management
```bash
# Display tracked repository count and last run metadata
python -m resume_buddy.cli summary

# Clear the database state completely
python -m resume_buddy.cli clear-instance
```

---

## Automation & Scheduling

### GitHub Actions
Resume Buddy includes a workflow at [`.github/workflows/weekly_sync.yml`](.github/workflows/weekly_sync.yml) that can run on a weekly schedule.

Configure the following secrets in GitHub Repository Settings:
- `RESUME_BUDDY_GITHUB_USERNAME`
- `RESUME_BUDDY_GITHUB_TOKEN`
- `GOOGLE_DOC_ID`
- `GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT`
- `GEMINI_API_KEY`
- `SMTP_USER`
- `SMTP_PASSWORD`
- `NOTIFICATION_EMAIL`

---

## Running Tests

Run the full pytest suite:

```bash
pytest -v
```
