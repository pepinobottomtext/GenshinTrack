#!/usr/bin/env bash
set -e
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "========================================================"
echo "  Build GenshinTrack Standalone per macOS (.app)"
echo "========================================================"

pip install fastapi "uvicorn[standard]" websockets opencv-python numpy rapidfuzz rapidocr-onnxruntime mss pywebview pyinstaller

pyinstaller --noconfirm --onedir --windowed \
    --name "GenshinTrack" \
    --icon "static/app_icon.png" \
    --add-data "static:static" \
    --add-data "genshin_7_2_catalog.json:." \
    --collect-all rapidocr_onnxruntime \
    desktop_app.py

echo "Build completata in dist/GenshinTrack.app"
