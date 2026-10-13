import os
from pathlib import Path
from typing import Dict, Any, List, Optional
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

class GoogleDocsManager:
    """
    Manages Google Docs API authentication and text insertions/updates to a specified resume document.
    """
    def __init__(self, credentials_path: Path, token_path: Path, doc_id: str, scopes: List[str]):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.doc_id = doc_id
        self.scopes = scopes
        self.service = None
        self._authenticate()

    def _authenticate(self):
        creds = None
        if self.token_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_path), self.scopes)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.credentials_path.exists():
                    raise FileNotFoundError(
                        f"Google Credentials file missing at '{self.credentials_path}'. "
                        "Please download OAuth client credentials from Google Cloud Console."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_path), self.scopes
                )
                creds = flow.run_local_server(port=0)

            with open(self.token_path, "w", encoding="utf-8") as token_file:
                token_file.write(creds.to_json())

        self.service = build("docs", "v1", credentials=creds)

    def get_document(self) -> Dict[str, Any]:
        """Reads document content and structure."""
        try:
            doc = self.service.documents().get(documentId=self.doc_id).execute()
            return doc
        except HttpError as e:
            raise RuntimeError(f"Failed to fetch Google Doc ({self.doc_id}): {e}")

    def find_heading_index(self, heading_text: str) -> Optional[int]:
        """
        Searches the document body for a target section heading (e.g. 'PROJECTS')
        and returns the insertion index right after that heading.
        """
        doc = self.get_document()
        content = doc.get("body", {}).get("content", [])

        for element in content:
            if "paragraph" in element:
                para = element["paragraph"]
                text_run = ""
                for elem in para.get("elements", []):
                    if "textRun" in elem:
                        text_run += elem["textRun"].get("content", "")
                
                if heading_text.lower() in text_run.lower().strip():
                    # Return the end index of this paragraph for insertion
                    return element.get("endIndex", 1) - 1

        return None

    def append_projects(self, formatted_projects: List[Dict[str, Any]], target_heading: str) -> int:
        """
        Inserts new projects under the target section heading in the Google Doc.
        Returns the number of projects successfully inserted.
        """
        if not formatted_projects:
            return 0

        target_index = self.find_heading_index(target_heading)
        requests = []
        
        # If target heading wasn't found, default to inserting at the end of document
        doc = self.get_document()
        if target_index is None:
            content = doc.get("body", {}).get("content", [])
            if content:
                target_index = content[-1].get("endIndex", 1) - 1
            else:
                target_index = 1
            
            # Create heading first
            heading_text = f"\n\n{target_heading.upper()}\n"
            requests.append({
                "insertText": {
                    "location": {"index": target_index},
                    "text": heading_text
                }
            })
            target_index += len(heading_text)

        # Prepare formatted text block for all projects
        full_text = "\n"
        for proj in formatted_projects:
            full_text += f"• {proj['title']} | {proj['tech_stack']}\n"
            full_text += f"  Link: {proj['url']}\n"
            for bullet in proj["bullets"]:
                full_text += f"  - {bullet}\n"
            full_text += "\n"

        requests.append({
            "insertText": {
                "location": {"index": target_index},
                "text": full_text
            }
        })

        try:
            self.service.documents().batchUpdate(
                documentId=self.doc_id,
                body={"requests": requests}
            ).execute()
            return len(formatted_projects)
        except HttpError as e:
            raise RuntimeError(f"Failed to update Google Doc: {e}")
