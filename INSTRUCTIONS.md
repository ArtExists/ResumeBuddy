# 📘 ResumeBuddy - Setup & Configuration Instructions

This guide provides explicit, step-by-step instructions to configure **ResumeBuddy** so it can scan your GitHub repositories and automatically insert newly created projects into your Google Docs resume.

---

## 📋 Table of Contents
1. [Step 1: Create GitHub Personal Access Token](#step-1-create-github-personal-access-token)
2. [Step 2: Google Cloud Console & OAuth Setup](#step-2-google-cloud-console--oauth-setup)
3. [Step 3: Locate Your Google Doc Resume ID](#step-3-locate-your-google-doc-resume-id)
4. [Step 4: Environment & Dependency Installation](#step-4-environment--dependency-installation)
5. [Step 5: Running ResumeBuddy](#step-5-running-resumebuddy)
6. [Step 6: Optional Automated Scheduling (Cron / Task Scheduler)](#step-6-optional-automated-scheduling)

---

## 🔑 Step 1: Create GitHub Personal Access Token

To allow ResumeBuddy to read your public and private GitHub repositories:

1. Log into your account on [GitHub.com](https://github.com).
2. Click your profile picture in the top right corner and navigate to **Settings**.
3. Scroll down the left sidebar and click **Developer Settings**.
4. Select **Personal access tokens** -> **Tokens (classic)** (or Fine-grained tokens).
5. Click **Generate new token** -> **Generate new token (classic)**.
6. Give the token a descriptive note (e.g., `ResumeBuddy Scanner`).
7. Under **Select scopes**, check:
   - `repo` (Full control of private repositories)
   - `read:user` (Read user profile data)
8. Click **Generate token** at the bottom of the page.
9. **Copy the generated token immediately**. You will paste this into your `.env` file as `GITHUB_TOKEN`.

---

## ☁️ Step 2: Google Cloud Console & OAuth Setup

To grant ResumeBuddy permission to update your Google Doc resume:

### 2.1 Create a Google Cloud Project
1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Log in with the Google Account that owns or has edit access to your resume Google Doc.
3. Click the project dropdown near the top logo and select **New Project**.
4. Name your project `ResumeBuddy` and click **Create**.

### 2.2 Enable Required APIs
1. In the Cloud Console search bar, search for **Google Docs API** and click on it.
2. Click **Enable**.
3. Next, search for **Google Drive API** and click on it.
4. Click **Enable**.

### 2.3 Configure OAuth Consent Screen
1. In the left navigation menu, go to **APIs & Services** -> **OAuth consent screen**.
2. Select **User Type**: **External** (or Internal if using Workspace) and click **Create**.
3. Fill in the required fields:
   - **App name**: `ResumeBuddy`
   - **User support email**: Your Google email
   - **Developer contact information**: Your Google email
4. Click **Save and Continue**.
5. On the **Scopes** tab, click **Save and Continue**.
6. On the **Test users** tab, click **+ ADD USERS** and add your own Google email address. (*Crucial for external apps in testing mode*).
7. Click **Save and Continue**.

### 2.4 Download OAuth Client Credentials
1. Navigate to **APIs & Services** -> **Credentials**.
2. Click **+ CREATE CREDENTIALS** at the top and choose **OAuth client ID**.
3. Select **Application type**: **Desktop app**.
4. Name it `ResumeBuddy Desktop Client` and click **Create**.
5. In the pop-up, click **DOWNLOAD JSON**.
6. Move the downloaded JSON file to your `ResumeBuddy/` root folder and rename it to `credentials.json`.

---

## 📄 Step 3: Locate Your Google Doc Resume ID

1. Open your resume in [Google Docs](https://docs.google.com).
2. Look at the URL in your browser address bar. It will look like this:
   ```text
   https://docs.google.com/document/d/1A2B3C4D5E6F7G8H9I0J_EXAMPLE_ID/edit
   ```
3. The **Document ID** is the long string of characters between `/d/` and `/edit`.
   - In the example above, the ID is `1A2B3C4D5E6F7G8H9I0J_EXAMPLE_ID`.
4. Make sure your Google Doc contains a heading line where project entries should be inserted (e.g., `PROJECTS` or `TECHNICAL PROJECTS`).
   - If not found, ResumeBuddy will create a `PROJECTS` heading at the end of the document.

---

## 💻 Step 4: Environment & Dependency Installation

1. Open a terminal / PowerShell prompt in the `ResumeBuddy` directory:
   ```bash
   cd c:\Users\ALOK\ResumeBuddy
   ```

2. Create and activate a Python virtual environment:
   - **Windows (PowerShell)**:
     ```powershell
     python -m venv venv
     .\venv\Scripts\Activate.ps1
     ```
   - **macOS / Linux**:
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```

3. Install required Python libraries:
   ```bash
   pip install -r requirements.txt
   ```

4. Create your `.env` configuration file by duplicating `.env.example`:
   - **Windows**: `copy .env.example .env`
   - **Linux/Mac**: `cp .env.example .env`

5. Open `.env` in your code editor and populate your credentials:
   ```env
   GITHUB_USERNAME=your_actual_github_username
   GITHUB_TOKEN=ghp_yourActualGitHubPersonalAccessToken
   GOOGLE_DOC_ID=1A2B3C4D5E6F7G8H9I0J_EXAMPLE_ID
   TARGET_SECTION_HEADING=PROJECTS
   GOOGLE_CREDENTIALS_FILE=credentials.json
   GOOGLE_TOKEN_FILE=token.json
   ```

---

## 🚀 Step 5: Running ResumeBuddy

### 5.1 Dry-Run Mode (Preview without modifying Google Docs)
Run the scanner in dry-run mode to see what projects are detected and how they will be formatted:
```bash
python main.py --dry-run
```

### 5.2 First-Time Live Execution (OAuth Authentication)
When running live for the first time:
```bash
python main.py
```
1. A browser window will automatically open asking you to sign into your Google Account.
2. Select your Google account.
3. If presented with a warning *"Google hasn't verified this app"*, click **Advanced** -> **Go to ResumeBuddy (unsafe)**.
4. Click **Continue** to grant permission.
5. ResumeBuddy will fetch your GitHub projects, insert new entries into your Google Doc, and create a `token.json` file for future automatic authentication.

### 5.3 Subsequent Runs & State Tracking
ResumeBuddy maintains a `synced_projects.json` state file. On subsequent runs, it will only process new repositories created after the last sync.

If you ever want to re-process all repositories ignoring saved state:
```bash
python main.py --force
```

---

## ⏰ Step 6: Optional Automated Scheduling

To automatically keep your resume up to date every day:

### Windows Task Scheduler
1. Open **Task Scheduler** in Windows.
2. Click **Create Basic Task** -> Name it `ResumeBuddy Sync`.
3. Set Trigger to **Daily**.
4. Set Action to **Start a program**:
   - **Program/script**: `c:\Users\ALOK\ResumeBuddy\venv\Scripts\python.exe`
   - **Add arguments**: `main.py`
   - **Start in**: `c:\Users\ALOK\ResumeBuddy`

### macOS / Linux Cron Job
Add a crontab entry to run daily at midnight:
```bash
0 0 * * * cd /path/to/ResumeBuddy && ./venv/bin/python main.py >> sync.log 2>&1
```
