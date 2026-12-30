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
    """删除项目条目；purge 时连带删除名下记录的 processed 目录，返回已删名字。

    只认工作区根下第一层的 processed_* 目录，其余一律不碰；
    项目目录里的用户数据文件始终保留。
    """
    store = _read()
    project = store.pop(project_id, None)
    _write(store)
    removed: list[str] = []
    if not project or not purge_processed:
        return removed
    ws = settings.workspace.resolve()
    for name in project.get("processed", []):
        if not name.startswith("processed_"):
            continue
        target = (ws / name).resolve()
        if target.parent != ws or not target.is_dir():
            continue
        shutil.rmtree(target, ignore_errors=True)
        removed.append(name)
    return removed


def list_processed_dirs() -> list[Path]:
    ws = settings.workspace
    try:
        return [e for e in ws.iterdir() if e.is_dir() and e.name.startswith("processed_")]
    except OSError:
        return []


def attach_processed(project_id: str, names: list[str]) -> None:
    """把对话轮次期间新出现的 processed 目录记到项目名下。"""
    if not names:
        return
    store = _read()
    project = store.get(project_id)
    if project is None:
        return
    rec = project.setdefault("processed", [])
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
