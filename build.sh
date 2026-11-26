#!/usr/bin/env bash
# Builds dist/ScreenWatcher-Setup-<version>.exe on Linux.
# Needs: python3 (3.10+), pip, makensis (apt install nsis)
set -euo pipefail
cd "$(dirname "$0")"

VERSION="${1:-1.0.0}"
VERSION="${VERSION#v}"

python3 -m pip install --quiet py-rattler pefile
python3 scripts/fetch_runtime.py build/runtime

mkdir -p dist
cd installer
makensis -V2 -DVERSION="$VERSION" installer.nsi
cd ..
ls -lh dist/
