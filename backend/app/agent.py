"""Conversation loop: OpenAI-compatible LLM <-> psrmcp tools, emitting UI events."""
import json
import logging
import re
from typing import Any, Callable

from openai import AsyncOpenAI

from .config import settings
from .mcp import bridge, tool_result_text

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是 PulseFlow，一个网页端的脉冲星数据处理助手，通过 psrmcp（MCP 服务器）驱动真实的脉冲星软件栈（dspsr / PSRCHIVE / tempo2 / PINT / psrcat / PRESTO）。

行为准则：
- 所有数据处理必须通过 psrmcp 工具完成；不要编造命令行用法或自己写脚本。
- plan_processing 返回处理计划时，先向用户复述计划要点并等待确认，用户确认后再调用 workflow_run。不要替用户直接确认。
- 长任务返回 job_id 时，用 job_get(wait_s=30) 等待完成，不要声称任务已完成。
- 工具返回末尾通常带“复现命令 / 调用流程”，在回复里只需汇总给出一次，不要每步重复。
- 用户使用中文时用中文回答；保持简洁、给出科学上正确的解释。"""

EventEmitter = Callable[[dict], None]


def _split_args(argstr: str) -> list[str]:
    """Split a key=value string on top-level commas, ignoring commas inside quotes/brackets."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = ""
    for ch in argstr:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return parts


def _coerce_value(v: str) -> Any:
    """Coerce an argument value into a JSON-native type when possible; ${…} refs and bare words stay strings."""
    v = v.strip().strip("`")
    try:
        return json.loads(v)
    except (ValueError, json.JSONDecodeError):
        return v


def parse_plan_steps(text: str) -> list[dict]:
    """Parse steps from plan_processing text -> [{id, tool, args}], best effort.

    Step lines look like "1. dedisperse (input=synth.fil, dm_override=0.001, nchan=1024)";
    numbered lines share the same format under Chinese and English plan headers. Parse failures only
    reduce editing capability, never affecting the original flow.
    """
    steps: list[dict] = []
    for line in text.splitlines():
        # a trailing note (— comment) may follow the line; match non-greedy up to the first closing paren
        m = re.match(r"^\s*\d+\.\s*([A-Za-z_]\w*)\s*\((.*?)\)", line.strip())
        if not m:
            continue
        tool, argstr = m.group(1), m.group(2)
        args: dict[str, Any] = {}
        for part in _split_args(argstr):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            args[k.strip()] = _coerce_value(v)
        steps.append({"id": tool, "tool": tool, "args": args})
    return steps


def to_openai_tool(tool: Any) -> dict:
    # mcp SDK >= 2.x uses snake_case, older versions camelCase — support both
    schema = (getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
              or {"type": "object", "properties": {}})
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": schema,
        },
    }


async def run_turn(
    history: list[dict],
    project_summary: str | None,
    emit: EventEmitter,
    session_key: str = "",
) -> str:
    """Run one user turn to completion, emitting protocol events via ``emit``.

    session_key is the project id ("" when none): tool calls run through that project's own psrmcp
    session, keeping artifacts and job queues isolated per project.

    Event shapes (all dicts with a "type" key):
      message_delta {text}                  streamed assistant text
      tool_start    {id, name, arguments}   a psrmcp tool call begins
      tool_end      {id, ok, summary}       tool finished; summary is a text preview
      plan          {id, text}              plan_processing output awaiting confirmation
      done          {}                      turn finished
      error         {message}
    """
    client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)
    tools = [to_openai_tool(t) for t in await bridge.list_tools(session_key)]

    convo: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if project_summary:
        convo.append({"role": "system", "content": f"当前项目上下文：\n{project_summary}"})
    convo.extend(history)

    final_text = ""
    for _ in range(settings.max_tool_iterations):
        stream = await client.chat.completions.create(
            model=settings.llm_model,
            messages=convo,  # type: ignore[arg-type]
            tools=tools,
            stream=True,
        )
        text_parts: list[str] = []
        calls: dict[int, dict] = {}
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta is None:
                continue
            if delta.content:
                text_parts.append(delta.content)
                emit({"type": "message_delta", "text": delta.content})
            for tc in delta.tool_calls or []:
                slot = calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function and tc.function.name:
                    slot["name"] = tc.function.name
                if tc.function and tc.function.arguments:
                    slot["arguments"] += tc.function.arguments

        final_text = "".join(text_parts)
        if not calls:
            emit({"type": "done"})
            return final_text

        ordered = sorted(calls.items())
        convo.append({
            "role": "assistant",
            "content": final_text or None,
            "tool_calls": [
                {
                    "id": slot["id"] or f"call_{idx}",
                    "type": "function",
                    "function": {"name": slot["name"], "arguments": slot["arguments"] or "{}"},
                }
                for idx, slot in ordered
            ],
        })

        for idx, slot in ordered:
            call_id = slot["id"] or f"call_{idx}"
            name = slot["name"]
            try:
                arguments = json.loads(slot["arguments"] or "{}")
                if not isinstance(arguments, dict):
                    arguments = {}
            except json.JSONDecodeError:
                arguments = {}
            emit({"type": "tool_start", "id": call_id, "name": name, "arguments": arguments})
            try:
                result = await bridge.call_tool(session_key, name, arguments)
                content = tool_result_text(result)
                ok = not bool(getattr(result, "isError", False))
            except Exception as exc:  # noqa: BLE001 - tool errors must reach the model
                log.exception("tool %s failed", name)
                content = f"工具执行失败: {exc}"
                ok = False
            # workflow summaries carry per-step status lines: keep enough chars for them
            emit({"type": "tool_end", "id": call_id, "ok": ok, "summary": content[:2000]})
            if name == "plan_processing":
                emit({
                    "type": "plan",
                    "id": call_id,
                    "text": content[:8000],
                    "steps": parse_plan_steps(content),
                })
            convo.append({"role": "tool", "tool_call_id": call_id, "content": content})

    emit({"type": "error", "message": "已达到单轮工具调用上限，请继续对话或新建会话。"})
    return final_text
