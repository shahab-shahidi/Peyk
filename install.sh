#!/usr/bin/env bash
set -euo pipefail

APP_NAME="Peyk"
APP_VERSION="1.0.31"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=================================================="
echo "   ✉️  Installing ${APP_NAME} v${APP_VERSION} (Native Desktop)"
echo "=================================================="

pkill -f "peyk_launcher.py" >/dev/null 2>&1 || true
pkill -f "uvicorn server:app.*8765" >/dev/null 2>&1 || true

if ! command -v python3 >/dev/null 2>&1; then
  echo "❌ Python 3 is required. Please install python3 first."
  exit 1
fi

install_system_deps() {
  if command -v dnf >/dev/null 2>&1; then
    echo ">>> Installing Fedora native dependencies (gtk4, webkitgtk6.0, python3-gobject)..."
    sudo dnf install -y python3 python3-gobject gtk4 webkitgtk6.0 libnotify curl xdg-utils || true
  elif command -v apt-get >/dev/null 2>&1; then
    echo ">>> Installing Ubuntu/Debian native dependencies..."
    sudo apt-get update -qq || true
    sudo apt-get install -y python3 python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 libnotify-bin curl xdg-utils 2>/dev/null       || sudo apt-get install -y python3 python3-venv python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 libnotify-bin curl xdg-utils || true
  elif command -v pacman >/dev/null 2>&1; then
    echo ">>> Installing Arch Linux native dependencies..."
    sudo pacman -S --needed --noconfirm python python-gobject gtk4 webkitgtk-6.0 libnotify curl xdg-utils || true
  elif command -v zypper >/dev/null 2>&1; then
    echo ">>> Installing openSUSE native dependencies..."
    sudo zypper --non-interactive install python3 python3-gobject gtk4 typelib-1_0-WebKit-6_0 libnotify-tools curl xdg-utils || true
  fi
}

SYSTEM_WIDE=1
if [ "${1:-}" = "--user" ] || [ "$(id -u)" -ne 0 ] && ! command -v sudo >/dev/null 2>&1; then
  SYSTEM_WIDE=0
fi

if [ "$SYSTEM_WIDE" -eq 1 ]; then
  if [ "$(id -u)" -ne 0 ]; then
    echo ">>> Requesting sudo permission for system-wide installation in /opt/peyk (use --user for local install)..."
    sudo -v || SYSTEM_WIDE=0
  fi
fi

if [ "$SYSTEM_WIDE" -eq 1 ]; then
  install_system_deps
  INSTALL_DIR="/opt/peyk"
  BIN_LINK="/usr/bin/peyk"
  APPS_DIR="/usr/share/applications"
  ICONS_BASE="/usr/share/icons/hicolor"
  AUTOSTART_DIR="/etc/xdg/autostart"

  sudo mkdir -p "$INSTALL_DIR/static" "$APPS_DIR" "$AUTOSTART_DIR" /usr/share/metainfo /usr/share/pixmaps
  sudo cp "$SCRIPT_DIR/server.py" "$SCRIPT_DIR/peyk_launcher.py" "$SCRIPT_DIR/requirements.txt" "$SCRIPT_DIR/README.md" "$SCRIPT_DIR/LICENSE" "$INSTALL_DIR/"
  [ -f "$SCRIPT_DIR/INSTALL-GUIDE-FA.txt" ] && sudo cp "$SCRIPT_DIR/INSTALL-GUIDE-FA.txt" "$INSTALL_DIR/"
  sudo install -m 755 "$SCRIPT_DIR/run.sh" "$INSTALL_DIR/run.sh"
  sudo chmod 755 "$INSTALL_DIR/peyk_launcher.py"
  sudo cp "$SCRIPT_DIR"/static/index.html "$SCRIPT_DIR"/static/manifest.json "$SCRIPT_DIR"/static/sw.js "$SCRIPT_DIR"/static/peyk-tex.js "$SCRIPT_DIR"/static/icon-*.png "$INSTALL_DIR/static/"
  sudo ln -sf "$INSTALL_DIR/run.sh" "$BIN_LINK"

  sudo cp "$SCRIPT_DIR/packaging/linux/peyk.desktop" "$APPS_DIR/peyk.desktop"
  sudo cp "$SCRIPT_DIR/packaging/linux/peyk.metainfo.xml" /usr/share/metainfo/peyk.metainfo.xml
  sudo cp "$SCRIPT_DIR/packaging/linux/peyk-daemon.desktop" "$AUTOSTART_DIR/peyk-daemon.desktop"
  for sz in 48 64 128 256 512; do
    sudo mkdir -p "$ICONS_BASE/${sz}x${sz}/apps"
    sudo cp "$SCRIPT_DIR/static/icon-${sz}.png" "$ICONS_BASE/${sz}x${sz}/apps/peyk.png"
  done
  sudo cp "$SCRIPT_DIR/static/icon-256.png" /usr/share/pixmaps/peyk.png

  command -v gtk-update-icon-cache >/dev/null 2>&1 && sudo gtk-update-icon-cache -f -t "$ICONS_BASE" >/dev/null 2>&1 || true
  command -v update-desktop-database >/dev/null 2>&1 && sudo update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
else
  INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/peyk-app"
  BIN_DIR="$HOME/.local/bin"
  APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  ICONS_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
  AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"

  mkdir -p "$INSTALL_DIR/static" "$BIN_DIR" "$APPS_DIR" "$AUTOSTART_DIR"
  cp "$SCRIPT_DIR/server.py" "$SCRIPT_DIR/peyk_launcher.py" "$SCRIPT_DIR/requirements.txt" "$SCRIPT_DIR/README.md" "$SCRIPT_DIR/LICENSE" "$INSTALL_DIR/"
  [ -f "$SCRIPT_DIR/INSTALL-GUIDE-FA.txt" ] && cp "$SCRIPT_DIR/INSTALL-GUIDE-FA.txt" "$INSTALL_DIR/"
  install -m 755 "$SCRIPT_DIR/run.sh" "$INSTALL_DIR/run.sh"
  chmod 755 "$INSTALL_DIR/peyk_launcher.py"
  cp "$SCRIPT_DIR"/static/index.html "$SCRIPT_DIR"/static/manifest.json "$SCRIPT_DIR"/static/sw.js "$SCRIPT_DIR"/static/peyk-tex.js "$SCRIPT_DIR"/static/icon-*.png "$INSTALL_DIR/static/"
  ln -sf "$INSTALL_DIR/run.sh" "$BIN_DIR/peyk"

  sed "s|^Exec=.*|Exec=$BIN_DIR/peyk|; s|^Icon=.*|Icon=$ICONS_BASE/256x256/apps/peyk.png|" "$SCRIPT_DIR/packaging/linux/peyk.desktop" > "$APPS_DIR/peyk.desktop"
  sed "s|^Exec=.*|Exec=$BIN_DIR/peyk --daemon|" "$SCRIPT_DIR/packaging/linux/peyk-daemon.desktop" > "$AUTOSTART_DIR/peyk-daemon.desktop"
  for sz in 48 64 128 256 512; do
    mkdir -p "$ICONS_BASE/${sz}x${sz}/apps"
    cp "$SCRIPT_DIR/static/icon-${sz}.png" "$ICONS_BASE/${sz}x${sz}/apps/peyk.png"
  done
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$ICONS_BASE" >/dev/null 2>&1 || true
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi

echo ""
echo "✅ Peyk v${APP_VERSION} installed successfully!"
echo "   Run 'peyk' from terminal or launch Peyk from your Applications menu."
