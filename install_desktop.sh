#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/applications"
ICON_ROOT="$HOME/.local/share/icons/hicolor"

mkdir -p "$APP_DIR"          "${ICON_ROOT}/scalable/apps"          "${ICON_ROOT}/256x256/apps"          "${ICON_ROOT}/128x128/apps"

cp -f "${SCRIPT_DIR}/static/icon.svg" "${ICON_ROOT}/scalable/apps/peyk.svg"
cp -f "${SCRIPT_DIR}/static/icon-256.png" "${ICON_ROOT}/256x256/apps/peyk.png"
cp -f "${SCRIPT_DIR}/static/icon-128.png" "${ICON_ROOT}/128x128/apps/peyk.png"

DESKTOP_FILE="${APP_DIR}/peyk.desktop"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Peyk
Name[fa]=پیک
GenericName=Peyk Mail
Comment=کلاینت ایمیل سه‌بعدی مدرن، سریع و محلی با تقویم و هوش مصنوعی
Exec=${SCRIPT_DIR}/run.sh
Icon=peyk
Terminal=false
Categories=Network;Email;
Keywords=Email;Mail;Gmail;Peyk;پیک;ایمیل;نامه;
StartupNotify=true
StartupWMClass=Peyk
EOF

chmod +x "${SCRIPT_DIR}/run.sh"
gtk-update-icon-cache -f -t "$ICON_ROOT" 2>/dev/null || true
update-desktop-database "$APP_DIR" 2>/dev/null || true
echo ">>> آیکون Peyk (پیک) با فرمت PNG و SVG در سیستم و منوی برنامه‌ها ثبت شد."
