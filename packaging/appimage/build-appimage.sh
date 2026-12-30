#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT_DIR"

echo ">>> Building standalone Peyk binary with PyInstaller..."
python3 -m pip install --upgrade pip pyinstaller -r requirements.txt
pyinstaller --noconfirm --clean --onedir --name peyk \
  --add-data "static:static" \
  --hidden-import uvicorn.logging \
  --hidden-import uvicorn.loops.auto \
  --hidden-import uvicorn.protocols.http.auto \
  --hidden-import uvicorn.protocols.websockets.auto \
  --hidden-import uvicorn.lifespan.on \
  --hidden-import multipart \
  peyk_launcher.py

echo ">>> Assembling AppDir..."
rm -rf AppDir
mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/256x256/apps AppDir/usr/share/metainfo
cp -r dist/peyk/* AppDir/usr/bin/
cp static/icon-256.png AppDir/peyk.png
cp static/icon-256.png AppDir/usr/share/icons/hicolor/256x256/apps/peyk.png
cp packaging/linux/peyk.desktop AppDir/peyk.desktop
sed -i 's|^Exec=.*|Exec=peyk|' AppDir/peyk.desktop
sed -i 's|^Icon=.*|Icon=peyk|' AppDir/peyk.desktop
cp AppDir/peyk.desktop AppDir/usr/share/applications/peyk.desktop
cp packaging/linux/peyk.metainfo.xml AppDir/usr/share/metainfo/peyk.metainfo.xml

cat <<'EOF' > AppDir/AppRun
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/peyk" "$@"
EOF
chmod +x AppDir/AppRun

if ! command -v appimagetool >/dev/null 2>&1; then
  echo ">>> Downloading appimagetool..."
  curl -fsSL -o /tmp/appimagetool https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x /tmp/appimagetool
  APPIMAGETOOL="/tmp/appimagetool"
else
  APPIMAGETOOL="appimagetool"
fi

VERSION="${1:-1.0.31}"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" AppDir "Peyk-${VERSION}-x86_64.AppImage"
chmod +x "Peyk-${VERSION}-x86_64.AppImage"
echo ">>> Done: Peyk-${VERSION}-x86_64.AppImage"
