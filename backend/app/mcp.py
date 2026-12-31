"""Per-project stdio connections to psrmcp.

One stdio psrmcp child per project: job queues, workflow state, and processed output
directories are naturally isolated per project — deleting a project stops its process and cleans
up its directories without touching other projects' artifacts. Conversations without a project use the "" default session.
"""
import asyncio
import logging
import os
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters, stdio_client

from .config import EFFECTIVE_CONFIG_PATH, TOOL_READ_TIMEOUT_S, settings

log = logging.getLogger(__name__)


class _Sess:
    """One stdio connection (one psrmcp child), spawned lazily."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.stack: AsyncExitStack | None = None
        self.session: ClientSession | None = None
        self.lock = asyncio.Lock()

    async def get(self) -> ClientSession:
        async with self.lock:
            if self.session is not None:
                return self.session
            command = settings.psrmcp_command
            log.info("starting psrmcp[%s] via %s", self.key or "default", command)
            stack = AsyncExitStack()
            try:
                # Pass the full environment through: the SDK's minimal default env strips
                # LD_LIBRARY_PATH, which dspsr/psrchive need to find CUDA/PSRCHIVE libs.
                # PSRMCP_CONFIG points to the merged config pulseflow generated (system
                # ~/.psrmcp.toml + overlay) — independent from system-wide psrmcp usage
                env = dict(os.environ)
                env["PSRMCP_CONFIG"] = str(EFFECTIVE_CONFIG_PATH)
                params = StdioServerParameters(command=command[0], args=list(command[1:]), env=env)
                read, write = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
            except BaseException:
                await stack.aclose()
                raise
            self.stack, self.session = stack, session
            log.info("psrmcp[%s] connected", self.key or "default")
            return session

    async def close(self) -> None:
        async with self.lock:
            if self.stack is not None:
                try:
                    # psrmcp occasionally exits uncleanly, making aclose raise or hang;
                    # bound it with a timeout so cleanup is never dragged down by the child
                    async with asyncio.timeout(10):
                        await self.stack.aclose()
                except Exception:  # noqa: BLE001
                    log.warning("psrmcp[%s] aclose failed (ignored)", self.key or "default")
            self.stack, self.session = None, None


class McpBridge:
    def __init__(self) -> None:
        self._sessions: dict[str, _Sess] = {}

    def _entry(self, key: str) -> _Sess:
        if key not in self._sessions:
            self._sessions[key] = _Sess(key)
        return self._sessions[key]

    async def start(self) -> None:
        """Kept for lifespan compatibility: sessions are spawned lazily on demand."""

    async def session(self, key: str = "") -> ClientSession:
        return await self._entry(key).get()

    async def list_tools(self, key: str = "") -> list[Any]:
        session = await self.session(key)
        return (await session.list_tools()).tools

    async def call_tool(self, key: str, name: str, arguments: dict) -> Any:
        session = await self.session(key)
        return await session.call_tool(name, arguments, read_timeout_seconds=TOOL_READ_TIMEOUT_S)

    async def stop_key(self, key: str) -> None:
        """Stop one project's (or the default) psrmcp child process."""
        if key in self._sessions:
            await self._sessions.pop(key).close()
            log.info("psrmcp[%s] stopped", key or "default")

    async def stop(self) -> None:
        for key in list(self._sessions):
            await self.stop_key(key)


bridge = McpBridge()


def tool_result_structured(result: Any) -> dict:
    """Machine-readable half of a tool response (MCP structuredContent)."""
    sc = getattr(result, "structured_content", None)
    return sc if isinstance(sc, dict) else {}


def tool_result_text(result: Any) -> str:
    """Flatten an MCP CallToolResult into plain text for the LLM and the UI."""
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        kind = getattr(block, "type", "")
        if kind == "text":
            parts.append(getattr(block, "text", ""))
        elif kind == "image":
            parts.append("[图片工件：已存入 psrmcp 工作区，可在文件面板查看]")
        elif kind == "resource_link":
            parts.append(f"[资源链接: {getattr(block, 'uri', '')}]")
        else:
            parts.append(f"[{kind or 'unknown'} 内容]")
    return "\n".join(p for p in parts if p) or "(工具无文本输出)"
