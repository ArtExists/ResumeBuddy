import json
from pathlib import Path
from typing import Set, Dict, Any, List
from datetime import datetime

class StateManager:
    """
    Manages persistence of synced repository states to avoid duplicate entries in Google Docs.
    """
    def __init__(self, state_file_path: Path):
        self.state_file_path = state_file_path
        self._state: Dict[str, Any] = self._load_state()

    def _load_state(self) -> Dict[str, Any]:
        if self.state_file_path.exists():
            try:
                with open(self.state_file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "synced_repos": [],
            "last_synced_at": None
        }

    def save_state(self) -> None:
        self._state["last_synced_at"] = datetime.utcnow().isoformat() + "Z"
        with open(self.state_file_path, "w", encoding="utf-8") as f:
            json.dump(self._state, f, indent=2)

    def get_synced_repo_names(self) -> Set[str]:
        return set(self._state.get("synced_repos", []))

    def is_repo_synced(self, repo_name: str) -> bool:
        return repo_name in self.get_synced_repo_names()

    def add_synced_repos(self, repo_names: List[str]) -> None:
        current = set(self._state.get("synced_repos", []))
        current.update(repo_names)
        self._state["synced_repos"] = sorted(list(current))
        self.save_state()
