#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT_DIR"

VERSION="${1:-1.0.31}"
echo ">>> Installing Freedesktop 24.08 runtime/SDK (if needed)..."
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub org.freedesktop.Platform//24.08 org.freedesktop.Sdk//24.08

echo ">>> Building Flatpak repo & single-file .flatpak bundle..."
flatpak-builder --user --force-clean --repo=flatpak-repo flatpak-build "packaging/flatpak/io.github.shahab_shahidi.Peyk.yml"
flatpak build-bundle flatpak-repo "Peyk-${VERSION}-x86_64.flatpak" "io.github.shahab_shahidi.Peyk" --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo
echo ">>> Done: Peyk-${VERSION}-x86_64.flatpak"
