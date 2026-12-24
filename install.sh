#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=========================================="
echo "   نصب و راه‌اندازی خودکار Peyk (پیک)"
echo "=========================================="

if ! command -v python3 >/dev/null 2>&1; then
  echo "خطا: Python 3 روی سیستم نصب نیست."
  exit 1
fi

chmod +x run.sh install_desktop.sh install_autostart.sh export_clean.sh install.sh

echo ">>> ۱/۳ ساخت محیط پایتون و نصب پیش‌نیازها..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
touch ".venv/.deps_ok"

echo ">>> ۲/۳ نصب آیکون‌های PNG/SVG و فعال‌سازی پایش پس‌زمینه..."
./install_desktop.sh
./install_autostart.sh

echo ">>> ۳/۳ اجرای Peyk..."
nohup ./run.sh >/tmp/peyk.log 2>&1 &

echo ""
echo "✓ نصب Peyk با موفقیت انجام شد!"
echo "  پنجره برنامه تا چند لحظه دیگر باز می‌شود."
echo "  آیکون Peyk در منوی برنامه‌ها ثبت شد و می‌توانید آن را به داک پین کنید."
