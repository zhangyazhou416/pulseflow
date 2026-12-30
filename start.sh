#!/usr/bin/env bash
# PulseFlow 一键启动/停止/重启
#   ./start.sh          启动 backend(8000) + frontend(5173)
#   ./start.sh stop     停止两者
#   ./start.sh restart  重启
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/backend/data/logs"
mkdir -p "$LOG_DIR"

http_ok() { curl -sf -m 2 "$1" >/dev/null 2>&1; }

wait_http() { # <url> <名称> [次数]
  local url="$1" name="$2" tries="${3:-60}"
  for _ in $(seq 1 "$tries"); do
    http_ok "$url" && return 0
    sleep 1
  done
  echo "✗ $name 未就绪: $url（日志见 $LOG_DIR）"
  return 1
}

kill_pattern() { # <pattern>：SIGTERM → 等退出 → SIGKILL
  # uvicorn 优雅关闭可能卡在 psrmcp 子进程上，必须等死透再升级强杀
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
    # setsid + disown：新会话脱离脚本，bash 不会把它当前台子进程死等，
    # 后续 stop 的 pkill 也能按命令行干净匹配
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
      # 5173 被占时 vite 会换端口，从日志里找实际地址
      grep -o 'Local:.*517[0-9]/' "$LOG_DIR/frontend.log" | tail -1
    fi
  fi
  echo "→ 浏览器打开 http://localhost:5173"
}

stop() {
  kill_pattern 'uvicorn app.main:app'
  kill_pattern 'node .*vite'
  kill_pattern 'npm run dev'
  echo "已停止（backend + frontend）"
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  *) echo "用法: $0 {start|stop|restart}"; exit 1 ;;
esac
