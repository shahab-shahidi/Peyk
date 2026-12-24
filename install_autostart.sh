#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"

cat > "${AUTOSTART_DIR}/peyk-daemon.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Peyk Background Sync
Comment=دریافت آنی ایمیل‌ها (IMAP IDLE) و اعلان سیستمی در پس‌زمینه
Exec=${SCRIPT_DIR}/run.sh --daemon
Icon=peyk
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

chmod +x "${SCRIPT_DIR}/run.sh"
echo ">>> سرویس پس‌زمینه Peyk برای اجرای خودکار هنگام روشن شدن سیستم ثبت شد."
