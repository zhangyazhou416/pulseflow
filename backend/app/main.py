"""PulseFlow FastAPI application: chat SSE + project/file API + psrmcp tool listing."""
import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from . import conversations, projects
from . import config
from .agent import run_turn
from .config import settings
from .mcp import bridge, tool_result_text

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    projects.purge_legacy_projects()
    await bridge.start()
    yield
    await bridge.stop()


app = FastAPI(title="PulseFlow", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _project_or_404(project_id: str) -> dict:
    try:
        return projects.get_project(project_id)
    except KeyError:
        raise HTTPException(404, "项目不存在")


@app.get("/api/health")
async def health():
    try:
        tool_count = len(await bridge.list_tools())
    except Exception as exc:
        raise HTTPException(502, f"psrmcp 不可用: {exc}")
    return {
        "status": "ok",
        "model": settings.llm_model,
        "psrmcp_tools": tool_count,
        "workspace": str(settings.workspace),
    }


@app.get("/api/tools")
async def tools():
    return [
        {"name": t.name, "description": (t.description or "").splitlines()[0] if t.description else ""}
        for t in await bridge.list_tools()
    ]


# ---- projects ----


class ProjectBody(BaseModel):
    name: str
    workspace: str | None = None  # 已废弃：工作区由 psrmcp 配置唯一确定


@app.get("/api/projects")
async def get_projects():
    return projects.list_projects()


@app.post("/api/projects")
async def post_project(body: ProjectBody):
    try:
        return projects.create_project(body.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/projects/{project_id}")
async def remove_project(project_id: str, purge: bool = Query(True)):
    # 先停掉该项目的 psrmcp 子进程，避免它持有/重建即将删除的目录
    await bridge.stop_key(project_id)
    removed = projects.delete_project(project_id, purge_processed=purge)
    conversations.delete(project_id)
    return {"ok": True, "removed_processed": removed}


# ---- conversation persistence (per project) ----


class ConversationBody(BaseModel):
    session_id: str
    turns: list[dict]


@app.get("/api/projects/{project_id}/conversation")
async def get_conversation(project_id: str):
    _project_or_404(project_id)
    return conversations.load(project_id)


@app.put("/api/projects/{project_id}/conversation")
async def put_conversation(project_id: str, body: ConversationBody):
    _project_or_404(project_id)
    conversations.save(project_id, body.session_id, body.turns)
    return {"ok": True}


@app.get("/api/projects/{project_id}/files")
async def project_files(project_id: str, path: str = Query(".")):
    project = _project_or_404(project_id)
    try:
        return projects.list_files(project["workspace"], path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/projects/{project_id}/file")
async def project_file(project_id: str, path: str):
    project = _project_or_404(project_id)
    try:
        target = projects.resolve_under(project["workspace"], path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)


# ---- data roots management (UI-managed psrmcp read_roots) ----


class DataRootBody(BaseModel):
    path: str


@app.get("/api/dataroots")
async def get_dataroots():
    roots = [str(r) for r in config.EFFECTIVE_CONFIG.get("data", {}).get("read_roots", [])]
    return {"workspace": str(settings.workspace), "extra_roots": config.load_extra_roots(), "roots": roots}


def _validated_root(root: str) -> Path:
    """根必须在 psrmcp 生效配置的 read_roots 白名单内，否则拒绝浏览。"""
    allow = [str(r) for r in config.EFFECTIVE_CONFIG.get("data", {}).get("read_roots", [])]
    rp = str(Path(root).expanduser().resolve())
    if rp not in allow:
        raise HTTPException(400, f"目录不在 read_roots 白名单内: {root}")
    return rp


@app.get("/api/roots/files")
async def roots_files(root: str = Query(...), path: str = Query(".")):
    rp = _validated_root(root)
    try:
        return projects.list_files(str(rp), path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/roots/file")
async def roots_file(root: str = Query(...), path: str = Query(...)):
    rp = _validated_root(root)
    try:
        target = projects.resolve_under(str(rp), path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)


@app.post("/api/dataroots")
async def add_dataroot(body: DataRootBody):
    p = Path(body.path).expanduser().resolve()
    if not p.is_dir():
        raise HTTPException(400, f"目录不存在或不是目录: {p}")
    roots = config.load_extra_roots()
    if str(p) != str(settings.workspace) and str(p) not in roots:
        roots.append(str(p))
        config.save_extra_roots(roots)
        config.generate_effective_config()
        await bridge.stop()  # 子进程惰性重建，重启后拿到新 read_roots
    return {"workspace": str(settings.workspace), "extra_roots": roots}


@app.delete("/api/dataroots")
async def remove_dataroot(path: str = Query(...)):
    roots = [r for r in config.load_extra_roots() if r != path]
    config.save_extra_roots(roots)
    config.generate_effective_config()
    await bridge.stop()
    return {"workspace": str(settings.workspace), "extra_roots": roots}


# ---- processed artifacts (workspace-level psrmcp output, not project-scoped) ----


def _processed_runs() -> list[tuple[str, object, float]]:
    """按修改时间倒序返回处理产物运行目录 (label, abs_path, mtime)。

    新版 psrmcp 布局 processed/<dataset>/<session>/，旧版根下 processed_* 兼容。
    """
    ws = settings.workspace
    out: list[tuple[str, object, float]] = []
    for rel in projects.list_processed_runs():
        p = ws / rel
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        parts = rel.split("/")
        label = rel if len(parts) == 1 else f"{parts[1]}/{parts[2]}"
        out.append((label, p, mtime))
    out.sort(key=lambda x: x[2], reverse=True)
    return out


@app.get("/api/processed")
async def processed_list():
    out = []
    for label, p, mtime in _processed_runs()[:30]:
        rel = p.relative_to(settings.workspace).as_posix()
        out.append({
            "name": label,
            "path": rel,
            "mtime": time.strftime("%m-%d %H:%M:%S", time.localtime(mtime)),
        })
    return out


@app.get("/api/processed/files")
async def processed_files(path: str = Query(".")):
    try:
        return projects.list_files(settings.workspace, path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/processed/file")
async def processed_file(path: str):
    try:
        target = projects.resolve_under(settings.workspace, path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)


# ---- chat (SSE) ----


class ChatBody(BaseModel):
    session_id: str
    message: str
    project_id: str | None = None
    history: list[dict] = []


def _project_summary(project_id: str | None) -> str | None:
    if not project_id:
        return None
    try:
        project = projects.get_project(project_id)
    except KeyError:
        return None
    return f"项目 {project['name']}，工作目录 {project['workspace']}"


def _artifact_snapshot() -> tuple[set[str], set[str]]:
    """快照当前的 processed 运行目录（相对路径）与 sessions 目录名，用于轮次前后 diff 归账。"""
    return set(projects.list_processed_runs()), {d.name for d in projects.list_session_dirs()}


def _attribute_artifacts(project_id: str | None, before: tuple[set[str], set[str]]) -> None:
    """把轮次期间新出现的 processed 运行目录 / sessions 目录记到项目名下。"""
    if not project_id:
        return
    bp, bs = before
    new_p = sorted(set(projects.list_processed_runs()) - bp)
    new_s = sorted({d.name for d in projects.list_session_dirs()} - bs)
    try:
        projects.attach_dirs(project_id, new_p, new_s)
    except Exception:  # noqa: BLE001 - 归账失败不影响对话
        logging.exception("attach dirs failed")


@app.post("/api/chat")
async def chat(body: ChatBody):
    queue: asyncio.Queue = asyncio.Queue()

    def emit(event: dict) -> None:
        queue.put_nowait(event)

    async def worker() -> None:
        # 归账：本轮对话期间新出现的 processed 运行目录 / sessions 目录记到项目名下
        # （项目专属 psrmcp 子进程只会在自己的轮次里产生新目录，归属精确）。
        before = _artifact_snapshot()
        try:
            await run_turn(body.history, _project_summary(body.project_id), emit,
                           session_key=body.project_id or "")
        except Exception as exc:  # noqa: BLE001 - every failure must reach the UI
            queue.put_nowait({"type": "error", "message": str(exc)})
        finally:
            _attribute_artifacts(body.project_id, before)
            queue.put_nowait({"type": "__end__"})

    async def gen():
        task = asyncio.create_task(worker())
        try:
            while True:
                event = await queue.get()
                if event["type"] == "__end__":
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            task.cancel()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- direct plan execution (edited steps, bypasses the LLM) ----


class PlanExecuteBody(BaseModel):
    project_id: str | None = None
    steps: list[dict]


@app.post("/api/plan/execute")
async def plan_execute(body: PlanExecuteBody):
    """按（可能修改过参数的）steps 直接执行 workflow_run，绕过 LLM。

    事件流与 /api/chat 同构：workflow_run 受理异步任务后用 job_get 轮询到
    结束，前端同一张工具卡从「运行中」翻到终态，流程图/会话存档照常更新。
    """
    queue: asyncio.Queue = asyncio.Queue()

    def emit(event: dict) -> None:
        queue.put_nowait(event)

    async def worker() -> None:
        key = body.project_id or ""
        call_id = "wf_" + uuid.uuid4().hex[:6]
        open_id: str | None = None  # 已发 tool_start 但还没发 tool_end 的卡片
        before = _artifact_snapshot()
        try:
            open_id = call_id
            emit({"type": "tool_start", "id": call_id, "name": "workflow_run",
                  "arguments": {"steps": body.steps}})
            res = await bridge.call_tool(key, "workflow_run", {"steps": body.steps})
            text = tool_result_text(res)
            ok = not bool(getattr(res, "isError", False))
            emit({"type": "tool_end", "id": call_id, "ok": ok, "summary": text[:600]})
            open_id = None
            if ok:
                m = re.search(r'"job_id":\s*"([A-Za-z0-9_]+)"', text)
                if m:
                    poll_id = call_id + "_p"
                    open_id = poll_id
                    emit({"type": "tool_start", "id": poll_id, "name": "job_get",
                          "arguments": {"job_id": m.group(1), "wait_s": 30}})
                    summary = ""
                    poll_ok = True
                    for _ in range(240):  # 240 × wait_s(30s) ≈ 2h 上限
                        res2 = await bridge.call_tool(
                            key, "job_get", {"job_id": m.group(1), "wait_s": 30})
                        summary = tool_result_text(res2)
                        poll_ok = not bool(getattr(res2, "isError", False))
                        busy = ('"status": "working"' in summary
                                or '"status": "pending"' in summary
                                or '"finished_at": null' in summary)
                        if not busy:
                            break
                    emit({"type": "tool_end", "id": poll_id, "ok": poll_ok,
                          "summary": summary[:600]})
                    open_id = None
        except Exception as exc:  # noqa: BLE001
            logging.exception("plan execute failed")
            if open_id:
                emit({"type": "tool_end", "id": open_id, "ok": False,
                      "summary": f"执行失败: {exc}"})
            emit({"type": "error", "message": str(exc)})
        finally:
            _attribute_artifacts(body.project_id, before)
            queue.put_nowait({"type": "__end__"})

    async def gen():
        task = asyncio.create_task(worker())
        try:
            while True:
                event = await queue.get()
                if event["type"] == "__end__":
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            task.cancel()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
