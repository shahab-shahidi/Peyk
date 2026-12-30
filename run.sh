#!/usr/bin/env bash
set -e

REAL_SELF="$(readlink -f "${BASH_SOURCE[0]}")"
SCRIPT_DIR="$(cd "$(dirname "$REAL_SELF")" && pwd)"
cd "$SCRIPT_DIR"

XDG_DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
USER_PEYK_DIR="${XDG_DATA}/peyk"
mkdir -p "$USER_PEYK_DIR"

USE_SYSTEM_PY=0
if [ -w "$SCRIPT_DIR" ]; then
  VENV_DIR="${SCRIPT_DIR}/.venv"
elif [ -f "${SCRIPT_DIR}/.venv/.deps_ok" ] && [ -x "${SCRIPT_DIR}/.venv/bin/python3" ]; then
  VENV_DIR="${SCRIPT_DIR}/.venv"
elif [ -f "${USER_PEYK_DIR}/venv/.deps_ok" ] && [ -x "${USER_PEYK_DIR}/venv/bin/python3" ]; then
  VENV_DIR="${USER_PEYK_DIR}/venv"
elif python3 -c "import fastapi, uvicorn, multipart" >/dev/null 2>&1; then
  USE_SYSTEM_PY=1
  VENV_DIR=""
else
  VENV_DIR="${USER_PEYK_DIR}/venv"
fi

if [ "$USE_SYSTEM_PY" -eq 0 ]; then
  if [ ! -d "$VENV_DIR" ]; then
    echo ">>> Creating Python virtual environment for Peyk in ${VENV_DIR}..."
    command -v notify-send >/dev/null 2>&1 && notify-send --app-name="پیک" -i peyk "پیک (Peyk)" "در حال آماده‌سازی اولیه محیط اجرا (فقط بار اول)..." >/dev/null 2>&1 || true
    python3 -m venv --system-site-packages "$VENV_DIR"
  elif [ -f "${VENV_DIR}/pyvenv.cfg" ] && grep -q "include-system-site-packages = false" "${VENV_DIR}/pyvenv.cfg" 2>/dev/null; then
    sed -i 's/include-system-site-packages = false/include-system-site-packages = true/' "${VENV_DIR}/pyvenv.cfg" 2>/dev/null || true
  fi
  if [ ! -f "${VENV_DIR}/.deps_ok" ]; then
    source "${VENV_DIR}/bin/activate"
    echo ">>> Installing Peyk Python dependencies (one-time setup)..."
    pip install --quiet --upgrade pip
    pip install --quiet -r "${SCRIPT_DIR}/requirements.txt"
    touch "${VENV_DIR}/.deps_ok"
  fi
  PY_BIN="${VENV_DIR}/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

if [ -x "/usr/bin/python3" ] && (compgen -G "/usr/lib64/python3*/site-packages/gi" >/dev/null 2>&1 || compgen -G "/usr/lib/python3/dist-packages/gi" >/dev/null 2>&1 || /usr/bin/python3 -c "import gi" >/dev/null 2>&1); then
  GUI_PY="/usr/bin/python3"
else
  GUI_PY="$PY_BIN"
fi

PORT="${PEYK_PORT:-8765}"
BASE_URL="http://127.0.0.1:${PORT}"
URL="${BASE_URL}"
if [ -n "${PEYK_OPEN_EMAIL_ID:-}" ]; then
  URL="${BASE_URL}/?open=${PEYK_OPEN_EMAIL_ID}"
fi

APP_VERSION="1.0.31"
APP_BUILD="1.0.31"

if [ -f "/usr/share/icons/hicolor/256x256/apps/peyk.png" ] && compgen -G "$HOME/.local/share/icons/hicolor/*/apps/peyk.*" >/dev/null 2>&1; then
  rm -f "$HOME/.local/share/icons/hicolor"/*/apps/peyk.* 2>/dev/null || true
fi
if [ -f "/usr/share/applications/peyk.desktop" ] && [ -f "$HOME/.local/share/applications/peyk.desktop" ]; then
  rm -f "$HOME/.local/share/applications/peyk.desktop" 2>/dev/null || true
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

DAEMON_ONLY=0
if [ "${1:-}" = "--daemon" ]; then
  DAEMON_ONLY=1
fi

SERVER_OK=0
if command -v curl >/dev/null 2>&1; then
  HEALTH_JSON="$(curl -s --max-time 0.35 "${BASE_URL}/api/health" 2>/dev/null || true)"
  if [[ "$HEALTH_JSON" == *'"app":"Peyk"'* || "$HEALTH_JSON" == *'"app": "Peyk"'* ]]; then
    if [[ "$HEALTH_JSON" == *"\"${APP_VERSION}\""* ]]; then
      SERVER_OK=1
    fi
  fi
fi

if [ "$DAEMON_ONLY" -eq 1 ]; then
  [ "$SERVER_OK" -eq 1 ] && exit 0
  if pgrep -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1; then
    pkill -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1 || true
    sleep 0.15
  fi
  exec "$PY_BIN" -m uvicorn server:app --host 127.0.0.1 --port "$PORT" --log-level warning --no-access-log
fi

if [ "$SERVER_OK" -eq 0 ]; then
  if pgrep -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1; then
    pkill -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1 || true
    sleep 0.12
  fi
  nohup "$PY_BIN" -m uvicorn server:app --host 127.0.0.1 --port "$PORT" --log-level warning --no-access-log >"${USER_PEYK_DIR}/server.log" 2>&1 </dev/null &
  for _ in $(seq 1 80); do
    if curl -s --max-time 0.15 "${BASE_URL}/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.05
  done
fi

GPU_MODE_VAL="${PEYK_GPU_MODE:-}"
if [ -z "$GPU_MODE_VAL" ] && [ -f "${USER_PEYK_DIR}/gpu_mode.txt" ]; then
  GPU_MODE_VAL="$(tr -d '[:space:]' < "${USER_PEYK_DIR}/gpu_mode.txt" 2>/dev/null || echo "")"
fi
if [ "$GPU_MODE_VAL" = "safe" ]; then
  export GSK_RENDERER="${GSK_RENDERER:-cairo}"
  export WEBKIT_DISABLE_DMABUF_RENDERER="${WEBKIT_DISABLE_DMABUF_RENDERER:-1}"
else
  export GSK_RENDERER="${GSK_RENDERER:-gl}"
fi
exec "$GUI_PY" "${SCRIPT_DIR}/peyk_launcher.py" --window-only "$URL"
