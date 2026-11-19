@echo off
setlocal
echo ========================================================
echo   Build GenshinTrack Standalone per Windows (.exe)
echo ========================================================
cd /d "%~dp0.."

python -m pip install --upgrade pip
pip install fastapi "uvicorn[standard]" websockets opencv-python numpy rapidfuzz rapidocr-onnxruntime mss pywebview pillow pyinstaller

python -c "from desktop_app import ensure_app_icon; ensure_app_icon()"

echo.
echo [1/2] Compilazione pacchetto cartella (avvio istantaneo)...
pyinstaller --noconfirm --onedir --windowed ^
    --name "GenshinTrack" ^
    --icon "static/app_icon.png" ^
    --add-data "static;static" ^
    --add-data "genshin_7_2_catalog.json;." ^
    --collect-all rapidocr_onnxruntime ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.protocols.websockets.auto ^
    --hidden-import uvicorn.lifespan.on ^
    desktop_app.py

echo.
echo [2/2] Compilazione singolo file eseguibile (GenshinTrack-Portable.exe)...
pyinstaller --noconfirm --onefile --windowed ^
    --name "GenshinTrack-Portable" ^
    --icon "static/app_icon.png" ^
    --add-data "static;static" ^
    --add-data "genshin_7_2_catalog.json;." ^
    --collect-all rapidocr_onnxruntime ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.protocols.websockets.auto ^
    --hidden-import uvicorn.lifespan.on ^
    desktop_app.py

echo.
echo ========================================================
echo Build completata con successo!
echo   - Singolo eseguibile: dist\GenshinTrack-Portable.exe
echo   - Cartella completa:  dist\GenshinTrack\GenshinTrack.exe
echo ========================================================
pause
