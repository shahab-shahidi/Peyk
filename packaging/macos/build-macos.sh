#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT_DIR"

ARCH_TAG="${1:-$(uname -m)}"
python3 -m pip install --upgrade pip pyinstaller
python3 -m pip install -r requirements.txt "pywebview>=5.0"
pyinstaller --noconfirm --clean packaging/macos/peyk-mac.spec

mkdir -p dist-mac dmg-stage
rm -rf dmg-stage/*
cp -R dist/Peyk.app dmg-stage/
ln -s /Applications dmg-stage/Applications

DMG_OUT="dist-mac/Peyk-1.0.31-macOS-${ARCH_TAG}.dmg"
rm -f "$DMG_OUT"
hdiutil create -volname "Peyk 1.0.31" -srcfolder dmg-stage -ov -format UDZO "$DMG_OUT"
echo ">>> Done: $DMG_OUT"
