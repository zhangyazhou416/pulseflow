"""Project store (JSON file) + safe workspace file listing.

psrmcp 被它的配置锁定在一个工作区里，所以项目 = 工作区下的一个子目录
（ws/projects/<名称>-<id>）。新建项目就是在这个工作区里开一个新目录，
全部路径访问都经 resolve() 越界检查。
"""
import json
import re
import shutil
import time
import uuid
from pathlib import Path

from .config import DATA_DIR, settings

STORE_PATH = DATA_DIR / "projects.json"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".gif", ".pdf"}
TEXT_EXTS = {".md", ".txt", ".json", ".toml", ".log", ".yaml", ".yml", ".csv"}
MAX_LIST_ENTRIES = 2000


def _read() -> dict[str, dict]:
    if STORE_PATH.exists():
        return json.loads(STORE_PATH.read_text(encoding="utf-8"))
    return {}


def _write(store: dict[str, dict]) -> None:
    STORE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def list_projects() -> list[dict]:
    return sorted(_read().values(), key=lambda p: p["created_at"])


def create_project(name: str) -> dict:
    """在工作区的 projects/ 下建一个新项目目录，作为左侧列表的一个新条目。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("项目名称不能为空")
    ws = settings.workspace
    if not ws.is_dir():
        raise ValueError(f"psrmcp 工作区不存在: {ws}")
    safe = re.sub(r'[/\\:*?"<>|\s]+', "-", name).strip("-") or "project"
    pid = uuid.uuid4().hex[:12]
    root = ws / "projects" / f"{safe}-{pid[:6]}"
    root.mkdir(parents=True, exist_ok=True)
    store = _read()
    project = {
        "id": pid,
        "name": name,
        "workspace": str(root),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    store[project["id"]] = project
    _write(store)
    return project


def get_project(project_id: str) -> dict:
    project = _read().get(project_id)
    if project is None:
        raise KeyError(project_id)
    return project


def delete_project(project_id: str, purge_processed: bool = True) -> list[str]:
    """删除项目条目；purge 时连带删除名下 processed 与 sessions 目录，返回已删名字。

    安全约束：只认工作区下第一层的 processed_*（根）与 sessions/<名字>
    （sessions/ 内），伪造 ../ 路径一律跳过；项目目录里的用户数据文件
    始终保留。
    """
    store = _read()
    project = store.pop(project_id, None)
    _write(store)
    removed: list[str] = []
    if not project or not purge_processed:
        return removed
    ws = settings.workspace.resolve()
    sess_root = (ws / "sessions").resolve()

    def _rm(name: str, parent: Path) -> bool:
        target = (parent / name).resolve()
        if target.parent != parent or not target.is_dir():
            return False
        shutil.rmtree(target, ignore_errors=True)
        removed.append(name)
        return True

    for name in project.get("processed", []):
        if name.startswith("processed_"):
            _rm(name, ws)
    for name in project.get("sessions", []):
        _rm(name, sess_root)
    return removed


def list_processed_dirs() -> list[Path]:
    ws = settings.workspace
    try:
        return [e for e in ws.iterdir() if e.is_dir() and e.name.startswith("processed_")]
    except OSError:
        return []


def list_session_dirs() -> list[Path]:
    ws = settings.workspace
    try:
        return [e for e in (ws / "sessions").iterdir() if e.is_dir()]
    except OSError:
        return []


def attach_dirs(project_id: str, processed: list[str], sessions: list[str]) -> None:
    """把对话轮次期间新出现的 processed / sessions 目录记到项目名下。"""
    if not processed and not sessions:
        return
    store = _read()
    project = store.get(project_id)
    if project is None:
        return
    for field, names in (("processed", processed), ("sessions", sessions)):
        rec = project.setdefault(field, [])
        for n in names:
            if n not in rec:
                rec.append(n)
    _write(store)


def resolve_under(workspace: str, rel: str) -> Path:
    root = Path(workspace).resolve()
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise PermissionError(f"路径越出项目工作区: {rel}")
    return target


def list_files(workspace: str, rel: str = ".") -> dict:
    root = resolve_under(workspace, rel)
    if not root.is_dir():
        raise ValueError("不是目录")
    ws_root = Path(workspace).resolve()
    children: list[dict] = []
    for entry in sorted(root.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if entry.name.startswith("."):
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        children.append({
            "name": entry.name,
            "path": str(entry.relative_to(ws_root)),
            "is_dir": entry.is_dir(),
            "size": stat.st_size,
        })
        if len(children) >= MAX_LIST_ENTRIES:
            break
    return {"path": rel, "children": children}


def file_kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in TEXT_EXTS:
        return "text"
    return "binary"
