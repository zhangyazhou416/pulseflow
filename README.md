# PulseFlow

脉冲星数据处理工作台 —— Claude 风格的网页对话框，内嵌 [psrmcp](https://github.com/zhangyazhou416/psrmcp)（MCP 服务器）与任意 OpenAI 兼容大模型。

## 架构

```
┌─────────────────────────── 浏览器 ───────────────────────────┐
│  文件面板        │   对话面板            │  流程面板          │
│  (项目工作区)    │   (流式回复+工具卡片)  │  (Vue Flow DAG)   │
└───────────────┴───────────┬───────────┴────────────────────┘
                            │ POST /api/chat (SSE 事件流)
                   ┌────────┴────────┐
                   │  backend (FastAPI)  │
                   │  · agent 循环       │  LLM ←→ 工具循环
                   │  · projects 管理    │
                   └───────┬──────┬──────┘
              stdio MCP │        │ OpenAI 兼容 API
        ┌───────────────┴──┐   ┌─┴──────────────┐
        │ psrmcp (MCP 服务器) │   │ DeepSeek/Qwen/… │
        │ 52 个工具·任务队列 │   └────────────────┘
        │ workflow 状态·工件 │
        └──────────────────┘
```

- **保留 MCP 作为边界**：pulseflow 不 import psrmcp 内部代码，只通过协议调用，两个仓库独立演进。
- **一个 psrmcp 进程服务所有会话**：任务队列和 workflow 状态在 psrmcp 侧持久化（SQLite）。
- **事件协议**（chat SSE）：`message_delta` / `tool_start` / `tool_end` / `plan` / `done` / `error`，
  每个工具调用同时生成一个流程图节点。

## 运行

一键启动（推荐）：

```bash
./start.sh           # 启动 backend(8000) + frontend(5173)，幂等
./start.sh stop      # 停止
./start.sh restart   # 重启
```

日志在 `backend/data/logs/`。首次使用先 `cp backend/.env.example backend/.env` 填 `LLM_API_KEY`。

手动启动：后端 `cd backend && uv run uvicorn app.main:app --port 8000`；前端 `cd frontend && npm install && npm run dev`（/api 已代理到 8000）。健康检查：`curl localhost:8000/api/health` 应返回 psrmcp 工具数量。

## 使用

1. psrmcp 被它的配置文件锁定在一个工作区里（`[server].workspace`），PulseFlow 自动读取，整个应用只有这一个工作区。
2. 左侧「＋ 新建」像 Claude/DeepSeek 的对话列表一样开新项目：只需名称，会在工作区 `projects/` 下创建同名目录，数据文件放进去即可处理。
3. 中间对话框描述需求；`plan_processing` 生成的计划会出现在工具卡片上，点「确认执行」后模型才会 `workflow_run`。
4. 右侧流程图实时显示每次工具调用的状态（运行中 / 完成 / 失败），滚轮缩放、拖拽平移。

## 路线图

- [x] v0：对话 + 工具卡片 + 项目文件树 + 实时流程图骨架
- [x] 会话持久化与历史回放（每项目一份对话档案，刷新/切换项目自动恢复，流程图随之重建）
- [ ] 计划确认卡片内联编辑（改参数再执行）
- [ ] 流程图从 psrmcp `workflow_run` 持久化状态渲染（不止单轮链式）
- [ ] 工具结果领域化渲染：plot 工件直出图、catalog 表格、quality 徽标
- [ ] 文件面板常用操作直达工具（不经过 LLM）
