"""Project store (JSON file) + safe workspace file listing.

psrmcp is locked by its config to one workspace, so a project = a subdirectory of it.
Following the uniqueness approach of psrmcp's dataset-keyed trees, project identity is derived
from the project name and never stored: code = sha256("projects:<clean_name>")[:6], and the
directory name and id are unified as <code>_<clean_name> (like psrmcp's <dataset-code>_<name>).
Same-named projects are always the same directory/id; if projects.json is lost, identities can be
recomputed from a disk scan. All path access goes through resolve() containment checks.
"""
import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from . import config as app_config
from .config import DATA_DIR, settings

STORE_PATH = DATA_DIR / "projects.json"
TOMBSTONES_PATH = DATA_DIR / "deleted_projects.json"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".gif", ".pdf"}
TEXT_EXTS = {".md", ".txt", ".json", ".toml", ".log", ".yaml", ".yml", ".csv"}
MAX_LIST_ENTRIES = 2000


def _read() -> dict[str, dict]:
    if STORE_PATH.exists():
        return json.loads(STORE_PATH.read_text(encoding="utf-8"))
    return {}


def _write(store: dict[str, dict]) -> None:
    STORE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_tombstones() -> set[str]:
    try:
        return set(json.loads(TOMBSTONES_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _save_tombstones(t: set[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TOMBSTONES_PATH.write_text(json.dumps(sorted(t), ensure_ascii=False, indent=2), encoding="utf-8")


PROJECT_NAME_MAX = 40  # same cap as psrmcp dataset names, keeps dirs/ids short


def derive_project_identity(name: str) -> tuple[str, str]:
    """Derive (code, clean_name) from a project name — same idea as psrmcp dataset keys:

    code = sha256("projects:<clean_name>")[:6]; deterministic, never stored, stable across restarts.
    clean_name keeps Unicode word characters (Chinese names work); everything else folds to "_".
    目录名与 id 统一为 f"{code}_{clean_name}"。
    """
    clean = re.sub(r"[^\w.+-]+", "_", name, flags=re.UNICODE).strip("._") or "project"
    clean = clean[:PROJECT_NAME_MAX]
    anchor = f"projects:{clean}"
    code = hashlib.sha256(anchor.encode("utf-8", "surrogatepass")).hexdigest()[:6]
    return code, clean


def _project_dir_name(name: str) -> str:
    code, clean = derive_project_identity(name)
    return f"{code}_{clean}"


def _scan_projects() -> dict[str, dict]:
    """Scan derived project directories under projects/ on disk (identity source when projects.json is lost).

    Tombstoned (deleted) directories are skipped so they do not resurrect.
    """
    ws = settings.workspace
    base = ws / "projects"
    tomb = _load_tombstones()
    found: dict[str, dict] = {}
    if not base.is_dir():
        return found
    try:
        entries = list(base.iterdir())
    except OSError:
        return found
    for d in entries:
        if not d.is_dir() or d.name in tomb:
            continue
        m = re.fullmatch(r"([0-9a-f]{6})_(.+)", d.name)
        if not m:
            continue  # Not a derived directory — ignore
        code, clean = m.groups()
        exp_code, exp_clean = derive_project_identity(clean)
        if code != exp_code or clean != exp_clean:
            continue  # Name does not re-derive to this code — do not misidentify
        try:
            mtime = d.stat().st_mtime
        except OSError:
            continue
        found[d.name] = {
            "id": d.name,
            "name": clean,
            "workspace": str(d),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime)),
        }
    return found


_DERIVED_ID_RE = re.compile(r"[0-9a-f]{6}_.+")


def purge_legacy_projects() -> None:
    """At startup, delete every legacy (random-id) project: entries, directories, conversation

    archives, attributed artifacts — all removed.
    Projects in derived format (id like <6hex>_<name>) are preserved. Leftover directories under
    """
    store = _read()
    for pid in [p for p in store if not _DERIVED_ID_RE.fullmatch(p)]:
        try:
            delete_project(pid, purge_processed=True)
        except Exception:  # noqa: BLE001 - one failure must not block the sweep
            pass
    # Leftover non-derived directories under projects/ (residue of deleted projects)
    base = settings.workspace / "projects"
    if base.is_dir():
        for d in list(base.iterdir()):
            if d.is_dir() and not _DERIVED_ID_RE.fullmatch(d.name):
                shutil.rmtree(d, ignore_errors=True)
    # Orphan conversation archives
    conv_dir = DATA_DIR / "conversations"
    if conv_dir.is_dir():
        keep = set(_read().keys())
        for f in conv_dir.glob("*.json"):
            if f.stem not in keep:
                try:
                    f.unlink()
                except OSError:
                    pass


def list_projects() -> list[dict]:
    store = _read()
    tomb = _load_tombstones()
    found = _scan_projects()
    missing = {k: v for k, v in found.items() if k not in store and k not in tomb}
    if missing:
        store.update(missing)  # Backfill metadata for derived projects found on disk (ids recompute deterministically)
        _write(store)
    return sorted((p for k, p in store.items() if k not in tomb), key=lambda p: p["created_at"])


def create_project(name: str) -> dict:
    """Create a project directory under <workspace>/projects/: identity is derived from the

    project name; same name means the same project (idempotent).
    Directory name/id = <code>_<clean_name> (like psrmcp <dataset-code>_<name>). If a same-named
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("项目名称不能为空")
    ws = settings.workspace
    if not ws.is_dir():
        raise ValueError(f"psrmcp 工作区不存在: {ws}")
    pid = _project_dir_name(name)
    root = ws / "projects" / pid
    store = _read()
    tomb = _load_tombstones()
    tomb.discard(pid)  # Recreating the same-named project revives it (clears the tombstone)
    _save_tombstones(tomb)
    if pid in store and Path(store[pid]["workspace"]).is_dir():
        return store[pid]  # Same-named project already exists: same dir/id, reuse it
    root.mkdir(parents=True, exist_ok=True)
    project = {
        "id": pid,
        "name": name,
        "workspace": str(root),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    store[pid] = project
    _write(store)
    return project


def get_project(project_id: str) -> dict:
    project = _read().get(project_id)
    if project is None:
        # Metadata lost: recompute identity from the derived dir name (read-only, no side effects)
        project = _scan_projects().get(project_id)
    if project is None:
        raise KeyError(project_id)
    return project


def _keyed_base() -> Path | None:
    """psrmcp 0.4.x dataset-keyed tree root: <workspace>/<process_dir> (default "processed").

    Reads [server].process_dir from the effective config; empty string disables keying; an absolute
    cannot be covered by the browse API and is treated as no keyed tree (legacy root-level scan fallback).
    """
    raw = str(app_config.EFFECTIVE_CONFIG.get("server", {}).get("process_dir", "processed") or "").strip()
    if not raw:
        return None
    ws = settings.workspace.resolve()
    p = Path(raw).expanduser()
    p = p.resolve() if p.is_absolute() else (ws / p).resolve()
    if p == ws or ws not in p.parents:
        return None
    return p


def delete_project(project_id: str, purge_processed: bool = True) -> list[str]:
    """删除项目条目；purge 时连带删除名下 processed 与 sessions 目录，返回已删名字。

    安全约束：processed 记录只认两种形态——
      · 旧版工作区根下的 processed_* 目录（单段名字）
      · 新版数据集分树 processed/<dataset>/<session>（相对工作区，深度 3）
    两种都经 resolve() 校验父目录，伪造 ../ 路径一律跳过；sessions/<名字>
    限定在 sessions/ 内；项目目录里的用户数据文件始终保留。
    """
    store = _read()
    project = store.pop(project_id, None)
    _write(store)
    # Tombstone the id so the surviving directory (user data is preserved) is not
    # resurrected by the disk scan; creating the same-named project clears it.
    tomb = _load_tombstones()
    tomb.add(project_id)
    _save_tombstones(tomb)
    removed: list[str] = []
    if not project or not purge_processed:
        return removed
    ws = settings.workspace.resolve()
    sess_root = (ws / "sessions").resolve()
    keyed = _keyed_base()

    def _rm(name: str, parent: Path) -> bool:
        target = (parent / name).resolve()
        if target.parent != parent or not target.is_dir():
            return False
        # A lingering psrmcp child can hold files for a moment: retry before giving up.
        for attempt in range(4):
            try:
                shutil.rmtree(target)
                removed.append(name)
                return True
            except OSError:
                if attempt == 3:
                    shutil.rmtree(target, ignore_errors=True)
                    return False
                time.sleep(1.0)
        return False

    def _rm_run(rel: str) -> bool:
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts:
            return False
        # Legacy: processed_* directly under the workspace root
        if len(p.parts) == 1 and rel.startswith("processed_"):
            return _rm(rel, ws)
        # New style: <process_dir>/<dataset>/<session>
        if keyed is None:
            return False
        target = (ws / rel).resolve()
        if target.parent.parent != keyed or not target.is_dir():
            return False
        shutil.rmtree(target, ignore_errors=True)
        removed.append(rel)
        try:
            target.parent.rmdir()  # 数据集目录空了就一起收掉，不空则保留其他会话
        except OSError:
            pass
        return True

    for name in project.get("processed", []):
        _rm_run(name)
    for name in project.get("sessions", []):
        _rm(name, sess_root)
    return removed


def list_processed_runs() -> list[str]:
    """工作区内的处理产物运行目录（相对工作区路径），供归账 diff 与面板列表使用。

    新版：<process_dir>/<dataset_code_name>/<session_marker>/（叶子层）
    旧版兼容：工作区根下 processed_<YYYYMMDD-HHMMSS>_<sid>/。
    """
    ws = settings.workspace
    runs: list[str] = []
    keyed = _keyed_base()
    if keyed is not None and keyed.is_dir():
        try:
            for ds in keyed.iterdir():
                if not ds.is_dir() or ds.name.startswith("."):
                    continue
                try:
                    for sess in ds.iterdir():
                        if sess.is_dir() and not sess.name.startswith("."):
                            runs.append(sess.relative_to(ws).as_posix())
                except OSError:
                    continue
        except OSError:
            pass
    try:
        for e in ws.iterdir():
            if e.is_dir() and e.name.startswith("processed_"):
                runs.append(e.name)
    except OSError:
        pass
    return runs


def list_session_dirs() -> list[Path]:
    ws = settings.workspace
    try:
        return [e for e in (ws / "sessions").iterdir() if e.is_dir()]
    except OSError:
        return []


def remove_run(rel: str) -> bool:
    """Delete one processed run directory by workspace-relative path.

    Accepts the two recognized shapes only: legacy processed_<ts>_<sid> under
    the workspace root, and processed/<dataset>/<session> under the keyed tree.
    """
    ws = settings.workspace.resolve()
    keyed = _keyed_base()
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return False
    if len(p.parts) == 1 and rel.startswith("processed_"):
        target = (ws / rel).resolve()
        if target.parent == ws and target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return True
        return False
    if keyed is not None and len(p.parts) == 3 and p.parts[0] == keyed.name:
        target = (ws / rel).resolve()
        if target.parent.parent == keyed and target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            parent = target.parent
            try:
                parent.rmdir()  # drop the dataset dir when no sessions remain
            except OSError:
                pass
            return True
    return False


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
