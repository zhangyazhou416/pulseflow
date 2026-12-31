"""Project store (JSON file) + safe workspace file listing.

psrmcp 被它的配置锁定在一个工作区里，所以项目 = 工作区下的一个子目录。
学习 psrmcp 数据集分树的唯一性做法：项目身份从项目名派生、不存储——
code = sha256("projects:<clean_name>")[:6]，目录名与 id 统一为
<code>_<clean_name>（同 psrmcp 的 <dataset-code>_<name>）；同名项目恒为
同一个目录/id，projects.json 丢了也能从磁盘扫描重算身份。
全部路径访问都经 resolve() 越界检查。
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
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".gif", ".pdf"}
TEXT_EXTS = {".md", ".txt", ".json", ".toml", ".log", ".yaml", ".yml", ".csv"}
MAX_LIST_ENTRIES = 2000


def _read() -> dict[str, dict]:
    if STORE_PATH.exists():
        return json.loads(STORE_PATH.read_text(encoding="utf-8"))
    return {}


def _write(store: dict[str, dict]) -> None:
    STORE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


PROJECT_NAME_MAX = 40  # 同 psrmcp 数据集名上限，避免目录/id 过长


def derive_project_identity(name: str) -> tuple[str, str]:
    """从项目名派生 (code, clean_name)，与 psrmcp 数据集 key 同一思路：

    code = sha256("projects:<clean_name>")[:6]，确定性、不存储、跨重启稳定；
    clean_name 保留 Unicode 字母数字（中文项目名可用），其余字符折叠成 "_"。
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
    """从磁盘 projects/ 扫描派生式项目目录（projects.json 丢失时的身份来源）。"""
    ws = settings.workspace
    base = ws / "projects"
    found: dict[str, dict] = {}
    if not base.is_dir():
        return found
    try:
        entries = list(base.iterdir())
    except OSError:
        return found
    for d in entries:
        if not d.is_dir():
            continue
        m = re.fullmatch(r"([0-9a-f]{6})_(.+)", d.name)
        if not m:
            continue  # 旧式/非派生目录不认，留给迁移或忽略
        code, clean = m.groups()
        exp_code, exp_clean = derive_project_identity(clean)
        if code != exp_code or clean != exp_clean:
            continue  # 目录名与派生规则不符，不误认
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
    """启动时清空所有旧式（随机 id）项目：条目、目录、对话档案、归账产物全删。

    保留派生格式的项目（id 形如 <6hex>_<name>）。projects/ 下不再符合派生
    规则的遗留目录也一并清扫。
    """
    store = _read()
    for pid in [p for p in store if not _DERIVED_ID_RE.fullmatch(p)]:
        try:
            delete_project(pid, purge_processed=True)
        except Exception:  # noqa: BLE001 - 单个失败不阻塞清扫
            pass
    # projects/ 下非派生格式的遗留目录（已删除项目的残留）
    base = settings.workspace / "projects"
    if base.is_dir():
        for d in list(base.iterdir()):
            if d.is_dir() and not _DERIVED_ID_RE.fullmatch(d.name):
                shutil.rmtree(d, ignore_errors=True)
    # 孤儿对话档案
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
    found = _scan_projects()
    missing = {k: v for k, v in found.items() if k not in store}
    if missing:
        store.update(missing)  # 扫描发现的派生项目回填元数据（幂等 id 已可从磁盘重算）
        _write(store)
    return sorted(store.values(), key=lambda p: p["created_at"])


def create_project(name: str) -> dict:
    """在工作区 projects/ 下建项目目录：身份由项目名派生，同名即同一项目（幂等）。

    目录名/id = <code>_<clean_name>（同 psrmcp <dataset-code>_<name>）。
    已存在同名项目（或同名目录）时直接返回/复活，不建重复目录。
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
    if pid in store and Path(store[pid]["workspace"]).is_dir():
        return store[pid]  # 同名项目已存在：同一个目录/id，直接复用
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
        # 元数据丢失时尝试从派生目录名重算身份（不写入，读路径无副作用）
        project = _scan_projects().get(project_id)
    if project is None:
        raise KeyError(project_id)
    return project


def _keyed_base() -> Path | None:
    """psrmcp 0.4.x 数据集分树根：<workspace>/<process_dir>（默认 processed）。

    取生效配置 [server].process_dir；空串表示禁用，绝对路径若不在工作区内
    则浏览接口覆盖不到，按无分树处理（旧版根下 processed_* 扫描兜底）。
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
        shutil.rmtree(target, ignore_errors=True)
        removed.append(name)
        return True

    def _rm_run(rel: str) -> bool:
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts:
            return False
        # 旧版：根下 processed_*
        if len(p.parts) == 1 and rel.startswith("processed_"):
            return _rm(rel, ws)
        # 新版：<process_dir>/<dataset>/<session>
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
