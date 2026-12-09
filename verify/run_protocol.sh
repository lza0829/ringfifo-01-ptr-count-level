#!/usr/bin/env bash
# 环队强制协议驱动入口：确保工具链环境后运行 run_protocol.py。
# 用法： bash verify/run_protocol.sh [--base http://127.0.0.1:13020]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 本机无 root 时 relocate 的 iverilog/yosys 工具链（若存在）
if [ -f /home/node/env.sh ]; then
  # shellcheck disable=SC1091
  source /home/node/env.sh
fi

# 优先用带依赖的 venv；驱动本身只用标准库，系统 python3 亦可
PY_BIN="${PYTHON:-/home/node/venv/bin/python}"
if [ ! -x "$PY_BIN" ]; then
  PY_BIN="$(command -v python3)"
fi
echo "[run_protocol.sh] python=$PY_BIN iverilog=$(command -v iverilog || true) yosys=$(command -v yosys || true)"

BASE="${BASE:-http://127.0.0.1:13020}"

# 若后端未在监听且本机有启动脚本，则后台拉起一个全新后端（计数从 0 开始口径更干净）
if ! "$PY_BIN" - <<'PY'
import urllib.request, sys
try:
    with urllib.request.urlopen("http://127.0.0.1:13020/api/health", timeout=3) as r:
        sys.exit(0 if r.status == 200 else 1)
except Exception:
    sys.exit(1)
PY
then
  if [ -x /home/node/run/start_backend.sh ]; then
    echo "[run_protocol.sh] 后端未就绪，使用 /home/node/run/start_backend.sh 后台启动"
    mkdir -p /home/node/run
    nohup /home/node/run/start_backend.sh > /home/node/run/backend_protocol.log 2>&1 &
    echo "[run_protocol.sh] 后端 PID=$!，日志 /home/node/run/backend_protocol.log"
  else
    echo "[run_protocol.sh] 警告：后端未运行且未找到 start_backend.sh；请先启动 backend（uvicorn app.main:app --port 13020）" >&2
  fi
fi

exec "$PY_BIN" "$HERE/run_protocol.py" --base "$BASE" "$@"
