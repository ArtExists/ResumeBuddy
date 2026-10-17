"""CLI command-line interface for Resume Buddy."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from resume_buddy.config import load_config
from resume_buddy.emailer import Emailer
from resume_buddy.main import ResumeBuddyOrchestrator
from resume_buddy.state import StateManager

# Ensure utf-8 encoding for Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Configure clean logging format
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("resume_buddy")


def build_parser() -> argparse.ArgumentParser:
    """Build argument parser for Resume Buddy CLI."""
    parser = argparse.ArgumentParser(
        prog="resume-buddy",
        description="Resume Buddy: Syncs GitHub repos to your resume and suggests industry trends.",
    )

    # Global options
    parser.add_argument(
        "--config",
        dest="config_path",
        type=str,
        default=None,
        help="Path to custom config.yaml file.",
    )
    parser.add_argument(
        "--env",
        dest="env_path",
        type=str,
        default=None,
        help="Path to custom .env file.",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Command: run
    run_parser = subparsers.add_parser("run", help="Run the sync pipeline.")
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the formatted email to the console and do NOT send via SMTP or modify state.",
    )
    run_parser.add_argument(
        "--include-existing",
        action="store_true",
        help="On first run (or forced), treat all existing repos as new instead of establishing baseline.",
    )

    # Command: test-email
    subparsers.add_parser("test-email", help="Send a test email to verify SMTP credentials.")

    # Command: reset-state / clear-instance
    subparsers.add_parser("reset-state", help="Reset SQLite database (clear seen repos and run history).")
    subparsers.add_parser("clear-instance", help="Reset/clear the SQLite database instance completely.")

    # Command: summary
    subparsers.add_parser("summary", help="Display current tracking state and last run metadata.")

    return parser


def cmd_run(args: argparse.Namespace) -> int:
    """Execute the 'run' command."""
    cfg = load_config(config_yaml_path=args.config_path, env_path=args.env_path)
    try:
        orchestrator = ResumeBuddyOrchestrator(config=cfg)
        result = orchestrator.run(
            dry_run=args.dry_run,
            include_existing=args.include_existing,
        )
        print(f"\n✅ Execution completed successfully! (Status: {result['status']}, Run ID: {result['run_id']})")
        return 0
    except Exception as e:
        logger.error("Run failed: %s", e)
        print(f"\n❌ Execution failed: {e}", file=sys.stderr)
        return 1


def cmd_test_email(args: argparse.Namespace) -> int:
    """Execute the 'test-email' command to verify SMTP delivery."""
    cfg = load_config(config_yaml_path=args.config_path, env_path=args.env_path)
    if not cfg.email.user or not cfg.email.password or not cfg.email.notification_email:
        print("❌ Cannot test email: SMTP_USER, SMTP_PASSWORD, or NOTIFICATION_EMAIL is missing in your configuration.")
        return 1

    print(f"📧 Connecting to SMTP server {cfg.email.host}:{cfg.email.port}...")
    emailer = Emailer(config=cfg.email)
    try:
        subject = f"{cfg.email.subject_prefix} Test Email Connection"
        text_content = (
            "Congratulations! Your Resume Buddy email configuration is working perfectly.\n"
            f"Delivered from: {cfg.email.user}\n"
            f"Delivered to:   {cfg.email.notification_email}\n"
        )
        html_content = (
            "<div style='font-family:sans-serif; padding:20px;'>"
            "<h2 style='color:#1e40af;'>🎉 Resume Buddy Email Connection Succeeded!</h2>"
            f"<p>Your SMTP credentials for <strong>{cfg.email.host}</strong> are verified.</p>"
            "</div>"
        )
        emailer.send_email(subject, html_content, text_content, dry_run=False)
        print(f"✅ Test email successfully sent to {cfg.email.notification_email}!")
        return 0
    except Exception as e:
        print(f"❌ Failed to deliver test email: {e}", file=sys.stderr)
        return 1


def cmd_reset_state(args: argparse.Namespace) -> int:
    """Execute the 'reset-state' command to clear SQLite state."""
    cfg = load_config(config_yaml_path=args.config_path, env_path=args.env_path)
    state_mgr = StateManager(cfg.app.state_db_path)
    state_mgr.reset_state()
    print(f"✅ SQLite state at '{cfg.app.state_db_path}' has been successfully reset.")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    """Execute the 'summary' command to print current state."""
    cfg = load_config(config_yaml_path=args.config_path, env_path=args.env_path)
    state_mgr = StateManager(cfg.app.state_db_path)

    seen_ids = state_mgr.get_seen_repo_ids()
    last_run = state_mgr.get_last_run()

    print("\n" + "=" * 50)
    print("📊 Resume Buddy State Summary")
    print("=" * 50)
    print(f"Database File:     {cfg.app.state_db_path}")
    print(f"Tracked Repos:     {len(seen_ids)}")
    if last_run:
        print(f"Last Run ID:       {last_run['id']}")
        print(f"Last Run Time:     {last_run['run_at']}")
        print(f"Last Run Status:   {last_run['status']}")
        print(f"New Repos Count:   {last_run['new_repos_count']}")
    else:
        print("Last Run:          No prior runs recorded.")
    print("=" * 50 + "\n")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "run":
        return cmd_run(args)
    elif args.command == "test-email":
        return cmd_test_email(args)
    elif args.command in ("reset-state", "clear-instance"):
        return cmd_reset_state(args)
    elif args.command == "summary":
        return cmd_summary(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
