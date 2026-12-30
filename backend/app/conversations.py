"""Per-project conversation persistence (JSON file, one per project)."""
import json
import time
from pathlib import Path

from .config import DATA_DIR

CONV_DIR = DATA_DIR / "conversations"


def _path(project_id: str) -> Path:
    return CONV_DIR / f"{project_id}.json"


def load(project_id: str) -> dict | None:
    try:
        return json.loads(_path(project_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(project_id: str, session_id: str, turns: list[dict]) -> None:
    CONV_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "session_id": session_id,
        "turns": turns,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _path(project_id).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def delete(project_id: str) -> None:
    try:
        _path(project_id).unlink(missing_ok=True)
    except OSError:
        pass
