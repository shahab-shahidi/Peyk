#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARENT_DIR="$(dirname "$SCRIPT_DIR")"
FOLDER_NAME="$(basename "$SCRIPT_DIR")"
OUT_ZIP="${PARENT_DIR}/Peyk.zip"

cd "$PARENT_DIR"
rm -f "$OUT_ZIP"
zip -r "$OUT_ZIP" "$FOLDER_NAME"   -x "*/.venv/*" "*/data/*" "*/__pycache__/*" "*.pyc" "*.db*"

echo ">>> بسته تمیز و بدون اطلاعات شخصی آماده شد:"
echo "    $OUT_ZIP"
