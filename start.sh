#!/usr/bin/env bash
# PulseFlow one-click start / stop / restart
#   ./start.sh          start backend (8000) + frontend (5173)
#   ./start.sh stop     stop both
#   ./start.sh restart  restart
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/backend/data/logs"
mkdir -p "$LOG_DIR"

http_ok() { curl -sf -m 2 "$1" >/dev/null 2>&1; }

wait_http() { # <url> <name> [tries]
  local url="$1" name="$2" tries="${3:-60}"
  for _ in $(seq 1 "$tries"); do
    http_ok "$url" && return 0
    sleep 1
  done
  echo "✗ $name 未就绪: $url（日志见 $LOG_DIR）"
  return 1
}

kill_pattern() { # <pattern>: SIGTERM -> wait for exit -> SIGKILL
  # uvicorn graceful shutdown can get stuck on the psrmcp child; wait for real death before SIGKILL
  pkill -f "$1" 2>/dev/null
  for _ in $(seq 1 10); do
    pgrep -f "$1" >/dev/null 2>&1 || return 0
    sleep 1
  done
  pkill -9 -f "$1" 2>/dev/null
  sleep 1
}

start() {
  if http_ok "http://localhost:8000/api/health"; then
    echo "• backend 已在运行（8000）"
  else
    echo "• 启动 backend…（首次会拉起 psrmcp，约几秒）"
    # setsid + disown: detach into a new session so bash never waits on it as a
    # foreground child, and later stop can match it cleanly by command line
    cd "$ROOT/backend"
    setsid nohup uv run uvicorn app.main:app --port 8000 >>"$LOG_DIR/backend.log" 2>&1 </dev/null &
    disown || true
    cd "$ROOT"
    if wait_http "http://localhost:8000/api/health" backend; then
      echo "✓ backend  http://localhost:8000  （日志 $LOG_DIR/backend.log）"
    fi
  fi

  if http_ok "http://localhost:5173/"; then
    echo "• frontend 已在运行（5173）"
  else
    echo "• 启动 frontend…"
    cd "$ROOT/frontend"
    setsid nohup npm run dev >>"$LOG_DIR/frontend.log" 2>&1 </dev/null &
    disown || true
    cd "$ROOT"
    if wait_http "http://localhost:5173/" frontend 30; then
      echo "✓ frontend http://localhost:5173  （日志 $LOG_DIR/frontend.log）"
    else
      # When 5173 is taken vite switches ports — read the actual URL from the log
      grep -o 'Local:.*517[0-9]/' "$LOG_DIR/frontend.log" | tail -1
    fi
  fi
  echo "→ 浏览器打开 http://localhost:5173"
}

stop() {
  kill_pattern 'uvicorn app.main:app'
  kill_pattern 'node .*vite'
  kill_pattern 'npm run dev'
  # Kill psrmcp children spawned by pulseflow itself (identified via the PSRMCP_CONFIG env var,
  # never touching your own psrmcp instances started elsewhere, e.g. in Claude Code)
  local effective="$ROOT/backend/data/psrmcp-effective.toml"
  for pid in $(pgrep -f 'run psrmcp' 2>/dev/null); do
    if tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | grep -q "^PSRMCP_CONFIG=$effective\$"; then
      kill "$pid" 2>/dev/null
    fi
  done
  sleep 1
  echo "已停止（backend + frontend + 本项目 psrmcp 子进程）"
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  *) echo "usage: $0 {start|stop|restart}"; exit 1 ;;
esac
