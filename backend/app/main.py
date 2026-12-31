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
from .mcp import bridge, tool_result_structured, tool_result_text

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
    workspace: str | None = None  # Deprecated: the workspace is fixed by the psrmcp config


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
    # Stop the project's psrmcp child first so it cannot hold/recreate the dirs being removed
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


class WriteFileBody(BaseModel):
    content: str


MAX_EDIT_BYTES = 5 * 1024 * 1024


def _write_text_file(target: Path, content: str) -> None:
    """Overwrite an existing text file, bounded in size."""
    if len(content.encode("utf-8")) > MAX_EDIT_BYTES:
        raise HTTPException(413, "文件超过 5MB，不支持在线编辑")
    try:
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise HTTPException(500, f"写入失败: {exc}")


@app.put("/api/projects/{project_id}/file")
async def put_project_file(project_id: str, path: str, body: WriteFileBody):
    project = _project_or_404(project_id)
    try:
        target = projects.resolve_under(project["workspace"], path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    _write_text_file(target, body.content)
    return {"ok": True}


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
    """The root must be in the effective config's read_roots allowlist, otherwise browsing is rejected."""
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


@app.put("/api/roots/file")
async def put_roots_file(body: WriteFileBody, root: str = Query(...), path: str = Query(...)):
    rp = Path(_validated_root(root))
    ws = settings.workspace.resolve()
    # External read roots are read-only here: only files inside the workspace are editable
    if rp != ws and ws not in rp.parents:
        raise HTTPException(403, "外部数据根为只读，不能编辑")
    try:
        target = projects.resolve_under(str(rp), path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    _write_text_file(target, body.content)
    return {"ok": True}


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
        await bridge.stop()  # Children respawn lazily and pick up the new read_roots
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
    """Processed run dirs by mtime descending (label, abs_path, mtime).

    New psrmcp layout processed/<dataset>/<session>/, with legacy root-level processed_* kept working.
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


@app.put("/api/processed/file")
async def put_processed_file(path: str, body: WriteFileBody):
    try:
        target = projects.resolve_under(settings.workspace, path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    _write_text_file(target, body.content)
    return {"ok": True}


@app.get("/api/processed/file")
async def processed_file(path: str):
    try:
        target = projects.resolve_under(settings.workspace, path)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)


@app.delete("/api/processed/run")
async def delete_processed_run(path: str = Query(...)):
    """Delete one processed run directory (workspace-relative path).

    Accepts the same shapes the attribution records use: legacy
    processed_<ts>_<sid> at the workspace root, and the new-style
    processed/<dataset>/<session> leaf under the keyed tree.
    """
    ok = projects.remove_run(path)
    if not ok:
        raise HTTPException(400, f"无法删除（不存在或路径不允许）: {path}")
    return {"ok": True}


@app.get("/api/processed/find-file")
async def processed_find_file(name: str = Query(...)):
    """Serve a file from the processed trees by bare filename.

    Tool summaries often mention generated plots by bare name only. Restricted
    to a bare filename (no path separators) searched under the processed trees.
    """
    if "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(400, "bare filename required")
    ws = settings.workspace
    matches: list[Path] = []
    base = ws / "processed"
    if base.is_dir():
        try:
            matches = [p for p in base.rglob(name) if p.is_file()]
        except OSError:
            matches = []
    if not matches and ws.is_dir():
        try:
            matches = [p for p in ws.glob(f"processed_*/**/{name}") if p.is_file()]
        except OSError:
            matches = []
    if not matches:
        raise HTTPException(404, f"processed 树内未找到: {name}")
    matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return FileResponse(matches[0])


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
    """Snapshot current processed run dirs (relative) and session dir names for turn diff attribution."""
    return set(projects.list_processed_runs()), {d.name for d in projects.list_session_dirs()}


def _attribute_artifacts(project_id: str | None, before: tuple[set[str], set[str]]) -> None:
    """Attach processed run dirs / sessions dirs that appeared during the turn to the project."""
    if not project_id:
        return
    bp, bs = before
    new_p = sorted(set(projects.list_processed_runs()) - bp)
    new_s = sorted({d.name for d in projects.list_session_dirs()} - bs)
    try:
        projects.attach_dirs(project_id, new_p, new_s)
    except Exception:  # noqa: BLE001 - attribution failure must not affect the conversation
        logging.exception("attach dirs failed")


@app.post("/api/chat")
async def chat(body: ChatBody):
    queue: asyncio.Queue = asyncio.Queue()

    def emit(event: dict) -> None:
        queue.put_nowait(event)

    async def worker() -> None:
        # Attribution: processed run dirs / sessions dirs that appeared during this turn
        # are attached to the project (a project's psrmcp child only creates new dirs in its own turns).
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
    """Run workflow_run directly with (possibly edited) steps, bypassing the LLM.

    Event stream is isomorphic to /api/chat: workflow_run accepts an async task, job_get polls
    until it finishes; the frontend flips the same tool card to its final state; flow graph and
    """
    queue: asyncio.Queue = asyncio.Queue()

    def emit(event: dict) -> None:
        queue.put_nowait(event)

    async def worker() -> None:
        key = body.project_id or ""
        call_id = "wf_" + uuid.uuid4().hex[:6]
        open_id: str | None = None  # card with tool_start sent but no tool_end yet
        before = _artifact_snapshot()
        try:
            open_id = call_id
            emit({"type": "tool_start", "id": call_id, "name": "workflow_run",
                  "arguments": {"steps": body.steps}})
            # async: psrmcp queues the job and returns immediately, so the
            # polling loop below can stream live progress to the UI
            res = await bridge.call_tool(
                key, "workflow_run", {"steps": body.steps, "execution_mode": "async"})
            text = tool_result_text(res)
            ok = not bool(getattr(res, "isError", False))
            emit({"type": "tool_end", "id": call_id, "ok": ok, "summary": text[:2000]})
            open_id = None
            if ok:
                m = re.search(r'"job_id":\s*"([A-Za-z0-9_]+)"', text)
                if m:
                    poll_id = call_id + "_p"
                    open_id = poll_id
                    emit({"type": "tool_start", "id": poll_id, "name": "job_get",
                          "arguments": {"job_id": m.group(1), "wait_s": 10}})
                    summary = ""
                    poll_ok = True
                    for _ in range(720):  # 720 x wait_s(10s) ~= 2h cap
                        res2 = await bridge.call_tool(
                            key, "job_get", {"job_id": m.group(1), "wait_s": 10})
                        summary = tool_result_text(res2)
                        poll_ok = not bool(getattr(res2, "isError", False))
                        # psrmcp exposes the full job state via structuredContent
                        sc = tool_result_structured(res2)
                        job = sc.get("job") or {}
                        status = str(job.get("status", ""))
                        busy = status in ("queued", "working")
                        # Stream live progress so the UI can show a bar and an ETA
                        emit({"type": "progress", "id": poll_id,
                              "progress": job.get("progress"),
                              "phase": str(job.get("phase", "")),
                              "elapsed_s": sc.get("elapsed_s"),
                              "eta_s": sc.get("eta_s")})
                        if not busy:
                            break
                    emit({"type": "tool_end", "id": poll_id, "ok": poll_ok,
                          "summary": summary[:2000]})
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
