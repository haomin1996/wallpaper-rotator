import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import state_dir


@dataclass
class State:
    paused: bool = False
    next_run: Optional[str] = None
    history: List[str] = field(default_factory=list)
    photo_ids: List[str] = field(default_factory=list)
    last_path: Optional[str] = None
    last_sha: Optional[str] = None
    last_photo_id: Optional[str] = None
    blacklist: List[str] = field(default_factory=list)
    blacklisted_photo_ids: List[str] = field(default_factory=list)
    favorites: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "paused": self.paused,
            "next_run": self.next_run,
            "history": self.history,
            "photo_ids": self.photo_ids,
            "last_path": self.last_path,
            "last_sha": self.last_sha,
            "last_photo_id": self.last_photo_id,
            "blacklist": self.blacklist,
            "blacklisted_photo_ids": self.blacklisted_photo_ids,
            "favorites": self.favorites,
        }


STATE_FILE = state_dir() / "state.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_state(path: Optional[Path] = None) -> State:
    path = path or STATE_FILE
    if not path.exists():
        return State(next_run=_now_iso())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return State(next_run=_now_iso())

    return State(
        paused=bool(data.get("paused", False)),
        next_run=data.get("next_run"),
        history=list(data.get("history", [])),
        photo_ids=list(data.get("photo_ids", [])),
        last_path=data.get("last_path"),
        last_sha=data.get("last_sha"),
        last_photo_id=data.get("last_photo_id"),
        blacklist=list(data.get("blacklist", [])),
        blacklisted_photo_ids=list(data.get("blacklisted_photo_ids", [])),
        favorites=list(data.get("favorites", [])),
    )


def save_state(state: State, path: Optional[Path] = None) -> None:
    path = path or STATE_FILE
    path.write_text(json.dumps(state.to_dict(), indent=2) + "\n", encoding="utf-8")


def touch_next_run(state: State, minutes: int) -> None:
    next_time = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    state.next_run = next_time.isoformat()


def next_run_datetime(state: State) -> Optional[datetime]:
    if not state.next_run:
        return None
    try:
        return datetime.fromisoformat(state.next_run)
    except ValueError:
        return None