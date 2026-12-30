"""Single long-lived stdio connection to the psrmcp MCP server.

psrmcp keeps its own SQLite job queue and persisted workflow state, so one
shared server process serves every web session - the same model Claude Code
uses when it spawns an MCP server as a subprocess.
"""
import asyncio
import logging
import os
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters, stdio_client

from .config import TOOL_READ_TIMEOUT_S, settings

log = logging.getLogger(__name__)


class McpBridge:
    def __init__(self) -> None:
        self._stack: AsyncExitStack | None = None
        self.session: ClientSession | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> ClientSession:
        async with self._lock:
            if self.session is not None:
                return self.session
            command = settings.psrmcp_command
            log.info("starting psrmcp via %s", command)
            stack = AsyncExitStack()
            try:
                # mcp SDK 默认只给子进程 HOME/PATH 等最小环境，会剥掉
                # LD_LIBRARY_PATH——dspsr/psrchive 都要靠它找 CUDA/PSRCHIVE
                # 库。这里透传后端自身环境，等价于从配置好的 shell 手动启动。
                params = StdioServerParameters(
                    command=command[0], args=list(command[1:]), env=dict(os.environ)
                )
                read, write = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
            except BaseException:
                await stack.aclose()
                raise
            self._stack, self.session = stack, session
            log.info("psrmcp connected")
            return session

    async def list_tools(self) -> list[Any]:
        session = await self.start()
        return (await session.list_tools()).tools

    async def call_tool(self, name: str, arguments: dict) -> Any:
        session = await self.start()
        return await session.call_tool(name, arguments, read_timeout_seconds=TOOL_READ_TIMEOUT_S)

    async def stop(self) -> None:
        async with self._lock:
            if self._stack is not None:
                await self._stack.aclose()
            self._stack, self.session = None, None


bridge = McpBridge()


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
