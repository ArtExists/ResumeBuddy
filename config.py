import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file if available
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

class Config:
    GITHUB_USERNAME = os.getenv("GITHUB_USERNAME", "")
    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
    GOOGLE_DOC_ID = os.getenv("GOOGLE_DOC_ID", "")
    TARGET_SECTION_HEADING = os.getenv("TARGET_SECTION_HEADING", "PROJECTS")
    
    GOOGLE_CREDENTIALS_FILE = Path(os.getenv("GOOGLE_CREDENTIALS_FILE", BASE_DIR / "credentials.json"))
    GOOGLE_TOKEN_FILE = Path(os.getenv("GOOGLE_TOKEN_FILE", BASE_DIR / "token.json"))
    STATE_FILE = Path(os.getenv("STATE_FILE", BASE_DIR / "synced_projects.json"))
    
    SCOPES = [
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/drive.file"
    ]

    @classmethod
    def validate(cls):
        missing = []
        if not cls.GITHUB_USERNAME:
            missing.append("GITHUB_USERNAME")
        if not cls.GITHUB_TOKEN:
            missing.append("GITHUB_TOKEN")
        if not cls.GOOGLE_DOC_ID:
            missing.append("GOOGLE_DOC_ID")
        
        return missing
