# 🚀 Resume Buddy

**Resume Buddy** is an automated assistant that bridges your ongoing software development on GitHub with your resume and career trajectory. On a scheduled cadence, it:
1. **Reads your resume** from a Google Doc using the Google Docs API (via Service Account auth).
2. **Inspects your GitHub account** for repositories it hasn't seen before.
3. **Drafts impactful resume bullet points & new skills** using an LLM Update Agent (following Google's XYZ formula: *"Accomplished [X] as measured by [Y], by doing [Z]"*).
4. **Researches industry trends & recommends domains** using an LLM Trend Agent grounded in modern demand.
5. **Emails you a formatted digest** via SMTP (STARTTLS). If no new repositories are found, it notifies you that your resume is up to date and delivers the latest industry trend research. If any API or pipeline step fails, it immediately sends an error alert email.

---

## 🏛️ Architecture & Rules

- **Deterministic Core**: The Google Docs fetcher, GitHub scanner, repository diff detector, state manager, and emailer are written in plain Python code.
- **LLM Exclusivity**: LLMs are used exclusively within `update_agent.py` and `trend_agent.py`.
- **Strict Pydantic Validation**: All LLM outputs are validated against Pydantic models with automated 1-retry fallback on schema/JSON parse failures.
- **Additive Only**: The update agent drafts additions only; it never rewrites or deletes existing resume content.
- **State Management**: Uses SQLite (`sqlite3`) to track seen repository IDs and run history. On first run, it establishes a baseline without treating existing repositories as new (unless `--include-existing` is supplied).
- **Privacy & Security**: Secrets are never hardcoded or leaked into logs (`safe_summary` masks tokens and credentials).

---

## 📁 Project Structure

```text
ResumeBuddy/
├── config.yaml                     # Application settings & section heading mappings
├── .env.example                    # Template for secrets and credentials
├── pyproject.toml                  # Project metadata, dependencies, and CLI script
├── templates/
│   ├── email.html                  # Responsive HTML report template
│   ├── email.txt                   # Plain-text report fallback
│   ├── error_email.html            # Alert template for pipeline errors
│   └── error_email.txt             # Plain-text error alert fallback
├── resume_buddy/
│   ├── __init__.py
│   ├── config.py                   # Type-safe loader merging .env and config.yaml
│   ├── docs_client.py              # Google Docs API client with heading parser
│   ├── github_client.py            # GitHub API client (repos, README, languages)
│   ├── state.py                    # SQLite persistence (seen_repositories, run_history)
│   ├── detector.py                 # Pure-code diff engine & baseline detector
│   ├── emailer.py                  # SMTP delivery with STARTTLS & Jinja2 rendering
│   ├── main.py                     # Orchestrator with error alert hooks
│   ├── cli.py                      # CLI commands (run, --dry-run, test-email, reset-state, summary)
│   └── agents/
│       ├── __init__.py
│       ├── llm.py                  # Abstract LLMProvider interface + Gemini implementation
│       ├── update_agent.py         # Drafts XYZ bullets & new skills in strict JSON
│       └── trend_agent.py          # Researches field trends & domain ideas in strict JSON
├── tests/                          # 50+ unit and end-to-end integration tests
├── .github/
│   └── workflows/
│       └── weekly_sync.yml         # GitHub Actions scheduled workflow
└── README.md
```

---

## 🛠️ Step-by-Step Setup Guide

Follow these steps to configure your credentials.

### Step 1: Create a Google Cloud Service Account & Share Your Google Doc

To allow Resume Buddy to read your Google Doc resume:

1. Visit the [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project (e.g., `Resume-Buddy`).
3. In the top search bar, search for **Google Docs API** and click **Enable**.
4. Go to **APIs & Services** > **Credentials**.
5. Click **Create Credentials** > **Service Account**.
   - Name: `resume-buddy-reader`
   - Click **Create and Continue**, then click **Done**.
6. Under the **Service Accounts** list, click on the newly created service account.
7. Go to the **Keys** tab > **Add Key** > **Create new key**.
8. Select **JSON** and click **Create**. A `.json` credentials file will download.
9. Move this file into your `ResumeBuddy/` directory and rename it to `credentials.json`.
10. **Share your Google Doc**:
    - Open your resume in Google Docs.
    - Copy the **Service Account Email** (e.g. `resume-buddy-reader@your-project.iam.gserviceaccount.com`).
    - Click **Share** in Google Docs and paste the service account email with **Viewer** access.
11. **Find your Document ID**:
    - Look at the Google Docs URL:
      `https://docs.google.com/document/d/1A2B3C4D5E6F7G8H9I0J_EXAMPLE_ID/edit`
    - The string between `/d/` and `/edit` is your `GOOGLE_DOC_ID`.

---

### Step 2: Create a GitHub Personal Access Token

To scan your repositories (including private repositories and README contents):

1. Go to [GitHub.com](https://github.com) > Click your profile icon > **Settings**.
2. Scroll to the bottom of the left sidebar and click **Developer settings**.
3. Select **Personal access tokens** > **Tokens (classic)**.
4. Click **Generate new token** > **Generate new token (classic)**.
5. Note: `Resume Buddy Scanner`.
6. Select scopes:
   - `repo` (Full control of private repositories, or `public_repo` if scanning only public repos)
   - `read:user`
7. Click **Generate token** and copy the token (`ghp_...`). You will paste this into `.env` as `GITHUB_TOKEN`.

---

### Step 3: Get a Google Gemini API Key

To power the Update Agent and Trend Agent:

1. Visit [Google AI Studio](https://aistudio.google.com/).
2. Sign in with your Google account.
3. Click **Get API key** > **Create API key**.
4. Copy the API key string (`AIza...`). You will paste this into `.env` as `GEMINI_API_KEY`.

---

### Step 4: Create a Gmail App Password (SMTP)

To deliver updates to your inbox using Gmail:

1. Go to your [Google Account Security Settings](https://myaccount.google.com/security).
2. Ensure **2-Step Verification** is turned ON.
3. In the search bar at the top of your Google Account page, type **App passwords** (or go to [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)).
4. App name: `Resume Buddy`.
5. Click **Create**. Google will display a 16-character password (e.g., `abcd efgh ijkl mnop`).
6. Copy this 16-character string into `.env` as `SMTP_PASSWORD` (without spaces).

---

## ⚙️ Environment & Configuration

### 1. Configure `.env`

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Populate the fields with the credentials from Steps 1–4:

```env
# GitHub Configuration
GITHUB_USERNAME=your_github_username
GITHUB_TOKEN=ghp_your_github_personal_access_token

# Google Docs Configuration
GOOGLE_DOC_ID=your_google_doc_id
GOOGLE_SERVICE_ACCOUNT_JSON=credentials.json

# LLM Configuration
GEMINI_API_KEY=AIzaSy_your_gemini_api_key

# Email (SMTP) Configuration
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your_email@gmail.com
SMTP_PASSWORD=your_gmail_16_char_app_password
NOTIFICATION_EMAIL=your_inbox@gmail.com
```

### 2. Configure `config.yaml`

Adjust your resume section headings, target career field, or repo filtering:

```yaml
app:
  name: "Resume Buddy"
  target_field: "Full-Stack Software Engineering"
  state_db_path: "resume_buddy.db"

google_docs:
  headings:
    projects: "Projects"     # Section heading for projects in your Google Doc
    skills: "Skills"         # Section heading for skills in your Google Doc

github:
  skip_forks: true           # Skip forked repositories
  skip_archived: true        # Skip archived repositories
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

## 💻 Installation & Usage

### 1. Setup Virtual Environment

Using `uv` (recommended):
```bash
uv venv
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

uv pip install -e .
```

Or using standard `venv`:
```bash
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

pip install -e .
```

### 2. Launch the Streamlit Web App (Recommended for UI & Others)

To launch the interactive web interface where you or other users can enter their GitHub username, Google Doc ID, Target Field, and email:

```bash
streamlit run app.py
```

Features in the Streamlit App:
- 📱 **Interactive Inputs**: Enterable GitHub username, token, Google Doc ID, Service Account credentials (file upload or inline paste), and Gemini API key.
- 📋 **Copyable Bullet Points**: Ready-to-copy Google XYZ-formula bullet points for newly scanned projects.
- 💡 **Extracted Skills**: Visual badges and comma-separated text ready to insert into your resume.
- 📄 **ATS Resume Optimizer**: Evaluates existing resume descriptions, estimates an overall ATS compatibility score (0-100), extracts high-value keywords for your field, and rewrites descriptions into impact-driven ATS bullets. Also includes a live sandbox for testing on the fly.
- 🎯 **Portfolio Project Recommendations**: 2 core in-depth architecture projects and 1 quick weekend project.
- 📈 **Industry Trends & Next Project Ideas**: Interactive cards tailored to the target role.
- 📧 **Full Email Preview**: Interactive rendered HTML email preview iframe.

---

### 3. Verify Email Credentials (CLI)

```bash
python -m resume_buddy.cli test-email
```
*Sends a verification email to `NOTIFICATION_EMAIL` to confirm SMTP connectivity.*

### 3. Dry-Run Mode (Preview without sending email)

```bash
python -m resume_buddy.cli run --dry-run
```
*Fetches your resume, checks GitHub, runs the LLM agents, and prints the exact email to your console without sending an email or modifying the SQLite state.*

### 4. Live Sync Run

```bash
python -m resume_buddy.cli run
```
*On the first run, stores all existing repositories as baseline. On subsequent runs, detects any newly added repositories, drafts bullet points + skills, researches trends, and delivers an email report.*

### 5. Inspect State or Clear the Instance

```bash
# View tracked repository count and last run metadata
python -m resume_buddy.cli summary

# Clear the database to reset baseline tracking (or use 'clear-instance')
python -m resume_buddy.cli reset-state
python -m resume_buddy.cli clear-instance
```
*In the Streamlit app, you can also click the **"🗑️ Clear Instance / Reset State"** button in the sidebar under **Section 6** to reset the SQLite database at any time.*

---

## ⏰ Scheduling

### Option A: GitHub Actions (Recommended)

Resume Buddy includes an automated GitHub Actions workflow at [`.github/workflows/weekly_sync.yml`](.github/workflows/weekly_sync.yml).

1. Push your repository to GitHub.
2. In your GitHub repository, go to **Settings** > **Secrets and variables** > **Actions**.
3. Add the following repository secrets:
   - `RESUME_BUDDY_GITHUB_USERNAME`
   - `RESUME_BUDDY_GITHUB_TOKEN`
   - `GOOGLE_DOC_ID`
   - `GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT`: Paste the raw text content of your `credentials.json` file.
   - `GEMINI_API_KEY`
   - `SMTP_USER`
   - `SMTP_PASSWORD`
   - `NOTIFICATION_EMAIL`
4. The workflow runs every Monday at 09:00 UTC and supports manual triggers via **Actions** > **Run workflow**.

---

### Option B: Linux / macOS Cron

Open your crontab editor:
```bash
crontab -e
```

Add a scheduled weekly cron entry (e.g., every Monday at 9:00 AM):
```cron
0 9 * * 1 cd /path/to/ResumeBuddy && /path/to/ResumeBuddy/.venv/bin/python -m resume_buddy.cli run >> /path/to/ResumeBuddy/cron.log 2>&1
```

---

### Option C: Windows Task Scheduler

To schedule a weekly run on Windows using PowerShell:

```powershell
$Action = New-ScheduledTaskAction -Execute "C:\Users\ALOK\ResumeBuddy\.venv\Scripts\python.exe" -Argument "-m resume_buddy.cli run" -WorkingDirectory "C:\Users\ALOK\ResumeBuddy"
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At 9:00am
Register-ScheduledTask -Action $Action -Trigger $Trigger -TaskName "ResumeBuddySync" -Description "Weekly GitHub Resume Buddy Sync"
```

---

## 🧪 Running Tests

Resume Buddy has a comprehensive test suite (55 tests) covering config loading, Google Docs parsing, GitHub fetching, SQLite state, pure-code detection, LLM agents with 1-retry fallback, email rendering, CLI commands, and GitHub Actions workflow syntax:

```bash
pytest -v
```
