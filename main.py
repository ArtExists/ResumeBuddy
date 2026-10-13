import argparse
import sys
from pathlib import Path
from config import Config
from src.state_manager import StateManager
from src.github_scanner import GitHubScanner
from src.resume_formatter import ResumeFormatter
from src.google_docs_manager import GoogleDocsManager

def parse_args():
    parser = argparse.ArgumentParser(
        description="ResumeBuddy: Scans GitHub repositories and updates your Google Docs resume with new projects."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan GitHub and display detected new projects without modifying Google Docs."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore state file and scan all non-fork repositories."
    )
    return parser.parse_args()

def main():
    args = parse_args()

    print("==================================================")
    print("🚀 ResumeBuddy - GitHub to Google Docs Resume Sync")
    print("==================================================")

    # 1. Validate environment
    missing_vars = Config.validate()
    if missing_vars:
        print(f"❌ Configuration error! Missing required environment variables: {', '.join(missing_vars)}")
        print("💡 Please copy '.env.example' to '.env' and fill in your details.")
        print("💡 See 'INSTRUCTIONS.md' for step-by-step guidance.")
        sys.exit(1)

    # 2. Initialize State Manager
    state_mgr = StateManager(Config.STATE_FILE)
    synced_names = set() if args.force else state_mgr.get_synced_repo_names()
    print(f"📦 Currently synced projects in state: {len(synced_names)}")

    # 3. Scan GitHub
    print(f"\n🔍 Scanning GitHub repositories for user '{Config.GITHUB_USERNAME}'...")
    scanner = GitHubScanner(Config.GITHUB_TOKEN, Config.GITHUB_USERNAME)
    try:
        all_repos = scanner.fetch_user_repositories(include_private=True, exclude_forks=True)
        print(f"✅ Found {len(all_repos)} total non-fork repositories.")
    except Exception as e:
        print(f"❌ Failed to fetch repositories from GitHub: {e}")
        sys.exit(1)

    # 4. Filter new repositories
    new_repos = scanner.filter_new_repositories(all_repos, synced_names)
    if not new_repos:
        print("🎉 No new GitHub projects found to add to your resume! Everything is up to date.")
        sys.exit(0)

    print(f"✨ Found {len(new_repos)} new repository(ies) to sync:")
    formatted_projects = []
    for repo in new_repos:
        formatted = ResumeFormatter.format_project_bullet(repo)
        formatted_projects.append(formatted)
        print(f"  • {formatted['title']} ({formatted['tech_stack']})")

    # If dry run, print summary and exit
    if args.dry_run:
        print("\n---------------- DRY RUN MODE ----------------")
        print("Formatted project blocks that would be inserted:\n")
        for proj in formatted_projects:
            print(ResumeFormatter.format_text_block(proj))
        print("----------------------------------------------")
        print("DRY RUN completed. Google Doc was NOT modified.")
        sys.exit(0)

    # 5. Connect to Google Docs and update
    print(f"\n📄 Connecting to Google Docs (ID: {Config.GOOGLE_DOC_ID})...")
    try:
        docs_mgr = GoogleDocsManager(
            credentials_path=Config.GOOGLE_CREDENTIALS_FILE,
            token_path=Config.GOOGLE_TOKEN_FILE,
            doc_id=Config.GOOGLE_DOC_ID,
            scopes=Config.SCOPES
        )
        print(f"✍️ Inserting projects under section: '{Config.TARGET_SECTION_HEADING}'...")
        inserted_count = docs_mgr.append_projects(formatted_projects, Config.TARGET_SECTION_HEADING)
        print(f"✅ Successfully inserted {inserted_count} project(s) into your Google Doc resume!")

        # 6. Update state file
        new_synced_names = [repo["name"] for repo in new_repos]
        state_mgr.add_synced_repos(new_synced_names)
        print("💾 State file updated successfully.")

    except Exception as e:
        print(f"❌ Failed to update Google Doc: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
