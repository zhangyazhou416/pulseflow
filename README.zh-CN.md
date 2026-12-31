# PulseFlow

[English](README.md) | **中文**

脉冲星数据处理工作台 —— Claude 风格的网页对话框，通过 [psrmcp](https://github.com/zhangyazhou416/psrmcp)
（封装 dspsr / PSRCHIVE / PRESTO / tempo2 / PINT / psrcat 的 MCP 服务器）与任意 OpenAI 兼容大模型对话处理数据。

<p align="center">
  <img src="docs/images/main.png" alt="PulseFlow 主界面" width="860" />
</p>

## 特性

- **流式对话 + 工具卡片** —— 每次 psrmcp 调用渲染为一张卡片（状态、参数、可折叠输出）；
  `plan_processing` 生成计划卡片，等你确认后才执行 `workflow_run`。
- **实时流程面板** —— 每次工具调用成为 Vue Flow DAG 的一个节点（可缩放/平移/拖宽），
  刷新页面后从历史自动重建。
- **多根文件浏览器** —— 文件面板浏览 psrmcp `read_roots` 里的所有目录：工作区、你的观测
  数据目录（如 `mydata`）、以及界面里添加的额外数据根；markdown / 代码 / 图片 / PDF 内联预览。
- **按项目隔离** —— 每个项目一个独立 psrmcp 子进程、独立任务队列、独立 `processed_xxx/`
  产物和对话档案；删除项目时全部连带清理。
- **会话持久化** —— 每个项目保留对话历史，刷新页面或切换项目自动恢复对话与流程图。
- **主题切换、面板拖拽** —— 深/浅色主题（持久化），侧栏与左栏三区高度均可拖拽调整。

## 架构

```
┌──────────────────────────── 浏览器 ──────────────────────────────┐
│  文件面板           │   对话面板           │   流程面板            │
│  (read_roots 树、   │   (流式回复 +        │   (Vue Flow DAG)     │
│   内联预览)         │    工具卡片)         │                      │
└──────────────────┴──────────────┬───────┴──────────────────────┘
                                  │ POST /api/chat（SSE 事件流）
                     ┌────────────┴────────────┐
                     │   backend (FastAPI)     │
                     │   · agent 循环          │   LLM ↔ 工具
                     │   · 项目/会话管理       │
                     └─────────┬────────┬──────┘
        stdio MCP（每项目一个）│        │ OpenAI 兼容 API
        ┌──────────────────────┴───┐  ┌─┴────────────────┐
        │ psrmcp (MCP 服务器)      │  │ DeepSeek/Qwen/…  │
        │ 52 个工具 · 任务队列     │  └──────────────────┘
        │ 每项目一个独立进程       │
        └──────────────────────────┘
```

- **保留 MCP 作为边界**：pulseflow 不 import psrmcp 内部代码，只通过协议调用，两个仓库独立演进。
- **每项目一个 psrmcp 进程**：任务队列、workflow 状态、`processed_xxx/` 产物按项目隔离；
  删除项目即停止其进程并连带清理。
- **事件协议**（chat SSE）：`message_delta` / `tool_start` / `tool_end` / `plan` / `done` / `error`，
  每个工具调用同时生成一个流程图节点。

## 快速开始

```bash
cp backend/.env.example backend/.env   # 填 LLM_API_KEY
./start.sh                             # backend :8000 + frontend :5173
# 打开 http://localhost:5173
```

`./start.sh stop` / `./start.sh restart` 同样可用；日志在 `backend/data/logs/`。
手动启动：`cd backend && uv run uvicorn app.main:app --port 8000` 与
`cd frontend && npm install && npm run dev`（需要 Node 20+ 与 [uv](https://docs.astral.sh/uv/)）。

健康检查：`curl localhost:8000/api/health` 应返回 psrmcp 工具数量。

## 配置分层

pulseflow 拉起的 psrmcp 子进程使用生成的分层配置：

```
~/.psrmcp.toml                    系统基底（backend/.env 里的 PSRMCP_CONFIG 指向它）
  + backend/psrmcp.pulseflow.toml 覆盖层（workspace、单进程并发上限等）
  + 界面管理的数据根目录          （data/extra_roots.json）
  = data/psrmcp-effective.toml    子进程实际读取的配置
```

pulseflow 不会改动你的系统 psrmcp 配置；数据根目录在界面里即可增删，无需编辑 TOML。

## 路线图

- [x] v0：对话 + 工具卡片 + 文件面板 + 实时流程图
- [x] 会话持久化与历史回放（按项目存档，流程图随历史重建）
- [x] 计划确认卡片内联编辑（改参数再执行）
- [x] 流程图从 psrmcp `workflow_run` 持久化状态渲染（workflow 卡片展开为逐步节点，随历史重建）
- [x] 工具结果领域化渲染：轮廓图直出、catalog 键值 chips、quality 徽标
- [x] 文件面板常用操作直达工具（不经过 LLM：右键文件 -> 折叠/质量检查/轮廓测量/RFI 扫描/标准轮廓）
