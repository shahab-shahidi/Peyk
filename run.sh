#!/usr/bin/env bash
set -e

REAL_SELF="$(readlink -f "${BASH_SOURCE[0]}")"
SCRIPT_DIR="$(cd "$(dirname "$REAL_SELF")" && pwd)"
cd "$SCRIPT_DIR"

XDG_DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
USER_PEYK_DIR="${XDG_DATA}/peyk"

USE_SYSTEM_PY=0
if [ -w "$SCRIPT_DIR" ]; then
  VENV_DIR="${SCRIPT_DIR}/.venv"
elif [ -f "${SCRIPT_DIR}/.venv/.deps_ok" ] && [ -x "${SCRIPT_DIR}/.venv/bin/python3" ]; then
  VENV_DIR="${SCRIPT_DIR}/.venv"
elif python3 -c "import fastapi, uvicorn, multipart" >/dev/null 2>&1; then
  USE_SYSTEM_PY=1
  VENV_DIR=""
else
  mkdir -p "$USER_PEYK_DIR"
  VENV_DIR="${USER_PEYK_DIR}/venv"
fi

if [ "$USE_SYSTEM_PY" -eq 0 ]; then
  if [ ! -d "$VENV_DIR" ]; then
    echo ">>> Creating Python virtual environment for Peyk in ${VENV_DIR}..."
    command -v notify-send >/dev/null 2>&1 && notify-send --app-name="پیک" -i peyk "پیک (Peyk)" "در حال آماده‌سازی اولیه محیط اجرا (فقط بار اول)..." >/dev/null 2>&1 || true
    python3 -m venv "$VENV_DIR"
  fi
  source "${VENV_DIR}/bin/activate"
  if [ ! -f "${VENV_DIR}/.deps_ok" ]; then
    echo ">>> Installing Peyk Python dependencies (one-time setup)..."
    pip install --quiet --upgrade pip
    pip install --quiet -r "${SCRIPT_DIR}/requirements.txt"
    touch "${VENV_DIR}/.deps_ok"
  fi
  PY_BIN="${VENV_DIR}/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

PORT="${PEYK_PORT:-8765}"
BASE_URL="http://127.0.0.1:${PORT}"
URL="${BASE_URL}"
if [ -n "${PEYK_OPEN_EMAIL_ID:-}" ]; then
  URL="${BASE_URL}/?open=${PEYK_OPEN_EMAIL_ID}"
fi

APP_VERSION="1.0.1"
APP_BUILD="1.0.1"

SYS_ICON_PNG="/usr/share/icons/hicolor/256x256/apps/peyk.png"
if [ -f "$SYS_ICON_PNG" ]; then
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

PROFILE_DIR="${XDG_DATA}/peyk-chrome"
mkdir -p "${PROFILE_DIR}/Default"

RUNNING_APP=""
RUNNING_VER=""
RUNNING_BUILD=""
if command -v curl >/dev/null 2>&1; then
  read -r RUNNING_APP RUNNING_VER RUNNING_BUILD < <(
    curl -s --max-time 1 "${BASE_URL}/api/health" 2>/dev/null \
      | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('app',''), d.get('version',''), d.get('build',''))" 2>/dev/null || echo ""
  )
fi

BUILD_STAMP="${PROFILE_DIR}/.peyk_build"
if [ "$(cat "$BUILD_STAMP" 2>/dev/null || echo '')" != "$APP_BUILD" ]; then
  rm -f "${PROFILE_DIR}/Default/Favicons" "${PROFILE_DIR}/Default/Favicons-journal" 2>/dev/null || true
  echo "$APP_BUILD" > "$BUILD_STAMP" 2>/dev/null || true
fi

if [ "$DAEMON_ONLY" -eq 1 ]; then
  if [ "$RUNNING_APP" = "Peyk" ] && [ "$RUNNING_VER" = "$APP_VERSION" ] && [ "$RUNNING_BUILD" = "$APP_BUILD" ]; then
    exit 0
  fi
  if command -v fuser >/dev/null 2>&1; then
    fuser -k "${PORT}/tcp" >/dev/null 2>&1 || true
  else
    pkill -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1 || true
  fi
  sleep 0.3
  exec "$PY_BIN" -m uvicorn server:app --host 127.0.0.1 --port "$PORT"
fi

focus_existing_window() {
  if command -v wmctrl >/dev/null 2>&1; then
    local wid
    wid=$(wmctrl -lx 2>/dev/null | awk 'tolower($3) ~ /peyk/ {print $1; exit}')
    if [ -n "$wid" ]; then
      wmctrl -ia "$wid" 2>/dev/null && return 0
    fi
  fi
  if command -v xdotool >/dev/null 2>&1; then
    local wid
    wid=$(xdotool search --class Peyk 2>/dev/null | head -n 1)
    if [ -n "$wid" ]; then
      xdotool windowactivate "$wid" 2>/dev/null && return 0
    fi
  fi
  return 1
}

read -r WIN_W WIN_H WIN_X WIN_Y < <("$PY_BIN" "${SCRIPT_DIR}/peyk_launcher.py" --print-geometry 2>/dev/null || echo "1088 620 136 74")

launch_window() {
  CHROME_BIN=""
  for cand in google-chrome google-chrome-stable chromium chromium-browser brave-browser microsoft-edge vivaldi vivaldi-stable; do
    if command -v "$cand" >/dev/null 2>&1; then
      CHROME_BIN="$cand"
      break
    fi
  done

  if [ -n "$CHROME_BIN" ]; then
    OZONE_ARGS=()
    if [ -n "${WAYLAND_DISPLAY:-}" ] || [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
      OZONE_ARGS=(--ozone-platform-hint=auto --enable-features=WaylandWindowDecorations --enable-wayland-ime)
    elif [ -n "${DISPLAY:-}" ]; then
      OZONE_ARGS=(--ozone-platform=x11)
    fi

    "$CHROME_BIN" \
      "${OZONE_ARGS[@]}" \
      --user-data-dir="$PROFILE_DIR" \
      --class=Peyk \
      --name=Peyk \
      --no-first-run \
      --no-default-browser-check \
      --window-size="${WIN_W},${WIN_H}" \
      --window-position="${WIN_X},${WIN_Y}" \
      --app="$URL" >/dev/null 2>&1 &
  else
    xdg-open "$URL" >/dev/null 2>&1 &
  fi
}

if [ "$RUNNING_APP" = "Peyk" ] && [ "$RUNNING_VER" = "$APP_VERSION" ] && [ "$RUNNING_BUILD" = "$APP_BUILD" ]; then
  if focus_existing_window; then
    exit 0
  fi
  echo ">>> Peyk background daemon already running at $BASE_URL — opening window..."
  launch_window
  exit 0
fi

if command -v fuser >/dev/null 2>&1; then
  fuser -k "${PORT}/tcp" >/dev/null 2>&1 || true
else
  pkill -f "uvicorn server:app.*--port ${PORT}" >/dev/null 2>&1 || true
fi
sleep 0.3

(
  sleep 1.1
  launch_window
) &

echo ">>> Peyk v${APP_VERSION} running at $BASE_URL (${WIN_W}x${WIN_H} at ${WIN_X},${WIN_Y})"
exec "$PY_BIN" -m uvicorn server:app --host 127.0.0.1 --port "$PORT"
