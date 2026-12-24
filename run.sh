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

APP_VERSION="1.0.0"
APP_BUILD="1.0.0"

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

read -r WIN_W WIN_H WIN_X WIN_Y <<EOF
$(python3 - "${PROFILE_DIR}" <<'PY'
import json, os, re, subprocess, sys

profile_dir = sys.argv[1]
sw, sh = 1920, 1080

try:
    out = subprocess.check_output(["xrandr", "--current"], stderr=subprocess.DEVNULL, text=True)
    m = (
        re.search(r"primary\s+(\d+)x(\d+)", out)
        or re.search(r"connected\s+(\d+)x(\d+)", out)
        or re.search(r"(\d+)x(\d+)\s+\d+\.\d+\*", out)
        or re.search(r"current\s+(\d+)\s*x\s*(\d+)", out)
    )
    if m:
        sw, sh = int(m.group(1)), int(m.group(2))
except Exception:
    try:
        out = subprocess.check_output(["xdpyinfo"], stderr=subprocess.DEVNULL, text=True)
        m = re.search(r"dimensions:\s+(\d+)x(\d+)\s+pixels", out)
        if m:
            sw, sh = int(m.group(1)), int(m.group(2))
    except Exception:
        pass

if sw < sh:
    sw, sh = max(1280, sh), max(760, sw)

w = max(1060, int(sw * 0.89))
h = max(640, int(sh * 0.86))
if h > int(w * 0.66):
    h = int(w * 0.62)

x = max(0, (sw - w) // 2)
y = max(0, (sh - h) // 2)

prefs_path = os.path.join(profile_dir, "Default", "Preferences")
prefs = {}
if os.path.exists(prefs_path):
    try:
        with open(prefs_path, "r", encoding="utf-8") as f:
            prefs = json.load(f)
    except Exception:
        prefs = {}

placement = {
    "left": x,
    "top": y,
    "right": x + w,
    "bottom": y + h,
    "maximized": False,
    "work_area_left": 0,
    "work_area_top": 0,
    "work_area_right": sw,
    "work_area_bottom": sh,
}
prefs.setdefault("browser", {})
prefs["browser"]["window_placement"] = placement
prefs["browser"]["app_window_placement"] = placement
for k in list(prefs["browser"].keys()):
    if k.startswith("window_placement_"):
        prefs["browser"][k] = placement

try:
    with open(prefs_path, "w", encoding="utf-8") as f:
        json.dump(prefs, f)
except Exception:
    pass

print(f"{w} {h} {x} {y}")
PY
)
EOF

launch_window() {
  CHROME_BIN=""
  if command -v google-chrome >/dev/null 2>&1; then
    CHROME_BIN="google-chrome"
  elif command -v google-chrome-stable >/dev/null 2>&1; then
    CHROME_BIN="google-chrome-stable"
  elif command -v chromium >/dev/null 2>&1; then
    CHROME_BIN="chromium"
  elif command -v chromium-browser >/dev/null 2>&1; then
    CHROME_BIN="chromium-browser"
  fi

  if [ -n "$CHROME_BIN" ]; then
    OZONE_ARGS=()
    if [ -n "${DISPLAY:-}" ]; then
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
