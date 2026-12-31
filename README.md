# PulseFlow

**English** | [中文](README.zh-CN.md)

A Claude-style web workbench for pulsar data processing — chat with your data through
[psrmcp](https://github.com/zhangyazhou416/psrmcp) (an MCP server wrapping dspsr / PSRCHIVE /
PRESTO / tempo2 / PINT / psrcat) and any OpenAI-compatible LLM.

<p align="center">
  <img src="docs/images/main.png" alt="PulseFlow main interface" width="860" />
</p>

## Features

- **Streaming chat with tool cards** — every psrmcp call renders as a card with status,
  arguments and expandable output; `plan_processing` produces a plan card that waits for
  your confirmation before `workflow_run` executes it.
- **Live flow panel** — every tool call becomes a node in a Vue Flow DAG (zoom / pan /
  resizable), rebuilt from history when you reload.
- **Multi-root file browser** — the file panel browses everything in psrmcp's
  `read_roots`: the workspace, your observation directories (e.g. `mydata`), plus any
  extra roots added from the UI. Preview markdown / code / images / PDF inline.
- **Per-project isolation** — each project gets its own psrmcp child process, job queue,
  `processed_xxx/` output and conversation archive; deleting a project cleans all of it up.
- **Conversation persistence** — every project keeps its chat history; refreshing the page
  or switching projects restores the conversation and the flow graph.
- **Theme switching, resizable panels** — dark/light themes (persisted), drag to resize
  the side panels and the three left sections.

## Architecture

```
┌──────────────────────────── Browser ─────────────────────────────┐
│  Files panel        │   Chat panel          │   Flow panel       │
│  (read_roots tree,  │   (streaming reply +  │   (Vue Flow DAG)   │
│   previews)         │    tool cards)        │                    │
└──────────────────┴──────────────┬────────┴────────────────────┘
                                  │ POST /api/chat (SSE events)
                     ┌────────────┴────────────┐
                     │   backend (FastAPI)     │
                     │   · agent loop          │   LLM ↔ tools
                     │   · projects/convers.   │
                     └─────────┬────────┬──────┘
        stdio MCP (per project)│        │ OpenAI-compatible API
        ┌──────────────────────┴───┐  ┌─┴────────────────┐
        │ psrmcp (MCP server)      │  │ DeepSeek/Qwen/…  │
        │ 52 tools · job queue     │  └──────────────────┘
        │ one process per project  │
        └──────────────────────────┘
```

- **MCP stays the boundary** — pulseflow never imports psrmcp internals; the two repos
  evolve independently, connected only through the protocol.
- **One psrmcp process per project** — job queues, workflow state and `processed_xxx/`
  outputs are isolated per project; deleting a project stops its process and cleans up.
- **Event protocol** (chat SSE): `message_delta` / `tool_start` / `tool_end` / `plan` /
  `done` / `error` — each tool call also creates a flow-graph node.

## Quick start

```bash
cp backend/.env.example backend/.env   # fill in LLM_API_KEY
./start.sh                              # backend :8000 + frontend :5173
# open http://localhost:5173
```

`./start.sh stop` / `./start.sh restart` are also available; logs land in
`backend/data/logs/`. Manual startup: `cd backend && uv run uvicorn app.main:app --port 8000`
and `cd frontend && npm install && npm run dev` (requires Node 20+, [uv](https://docs.astral.sh/uv/)).

Health check: `curl localhost:8000/api/health` returns the psrmcp tool count.

## Configuration layering

psrmcp children spawned by pulseflow use a generated config, layered as:

```
~/.psrmcp.toml          (system base, pointed to by PSRMCP_CONFIG in backend/.env)
  + backend/psrmcp.pulseflow.toml   (overlay: workspace, per-process job limit, …)
  + UI-managed extra data roots     (data/extra_roots.json, edited from the UI)
  = data/psrmcp-effective.toml      (what the spawned processes actually read)
```

This way pulseflow never touches your system psrmcp configuration, and data roots can be
managed from the UI without editing TOML.

## Roadmap

- [x] v0: chat + tool cards + file panel + live flow graph
- [x] Conversation persistence & replay (per project, with flow-graph rebuild)
- [x] Inline editing of plan cards (adjust parameters before executing)
- [x] Flow panel rendering from psrmcp `workflow_run` persisted state (workflow cards expand into per-step nodes, rebuilt from history)
- [x] Domain-specific tool-result rendering: inline plots, catalog chips, quality badges
- [x] Direct file-panel actions that bypass the LLM (right-click a file -> fold / quality / measure / RFI / standardize)
