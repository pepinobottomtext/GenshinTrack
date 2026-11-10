#!/usr/bin/env bash
set -e

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SRC_DIR"

echo "========================================================"
echo "  ✦ Installazione GenshinTrack (Linux Desktop App) ✦"
echo "========================================================"

# Se la cartella si trova su un disco secondario NTFS/exFAT (/run/media o /mnt) che non supporta symlink Linux,
# copia automaticamente l'applicazione nella Home Linux (~/.local/share/GenshinTrack)
test_symlink="$APP_DIR/.symlink_test_$$"
if [[ "$APP_DIR" == /run/media/* ]] || [[ "$APP_DIR" == /mnt/* ]] || ! ln -s "lib" "$test_symlink" 2>/dev/null; then
    rm -f "$test_symlink" 2>/dev/null || true
    APP_DIR="$HOME/.local/share/GenshinTrack"
    echo "[INFO] Rilevato disco esterno/NTFS ($SRC_DIR)."
    echo "       Copia automatica in '$APP_DIR' (filesystem nativo Linux)..."
    mkdir -p "$APP_DIR"
    cp -r "$SRC_DIR/"* "$APP_DIR/"
    rm -rf "$APP_DIR/.venv" 2>/dev/null || true
else
    rm -f "$test_symlink" 2>/dev/null || true
fi

PYTHON_BIN="$APP_DIR/.venv/bin/python"

# 0. Controllo automatico dipendenze di sistema (GTK3, WebKit2, GtkLayerShell, KDE/Wayland)
check_gi_deps() {
    python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1'); gi.require_version('GtkLayerShell', '0.1')" >/dev/null 2>&1
}

if ! check_gi_deps; then
    echo "[0/4] Installazione dipendenze di sistema mancanti (inserisci la password di Linux quando richiesto da sudo)..."
    if command -v pacman >/dev/null 2>&1; then
        sudo pacman -S --needed python python-pip python-gobject python-cairo gtk3 webkit2gtk-4.1 gtk-layer-shell libayatana-appindicator spectacle
    elif command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y python3 python3-venv python3-pip python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-gtklayershell-0.1 gir1.2-ayatanaappindicator3-0.1 kde-spectacle
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y python3 python3-pip python3-gobject python3-cairo gtk3 webkit2gtk4.1 gtk-layer-shell libayatana-appindicator-gtk3 spectacle
    fi
fi

if [ ! -x "$PYTHON_BIN" ]; then
    echo "[1/4] Creazione ambiente virtuale Python..."
    if command -v uv >/dev/null 2>&1; then
        uv venv "$APP_DIR/.venv" --system-site-packages
        uv pip install --python "$PYTHON_BIN" fastapi "uvicorn[standard]" websockets opencv-python numpy rapidfuzz rapidocr-onnxruntime mss pywebview
    else
        python3 -m venv --system-site-packages "$APP_DIR/.venv"
        "$PYTHON_BIN" -m pip install --upgrade pip
        "$PYTHON_BIN" -m pip install fastapi "uvicorn[standard]" websockets opencv-python numpy rapidfuzz rapidocr-onnxruntime mss pywebview
    fi
else
    echo "[1/4] Ambiente virtuale .venv trovato."
fi

echo "[2/4] Generazione icona applicazione..."
"$PYTHON_BIN" -c "import sys; sys.path.insert(0, '$APP_DIR'); from desktop_app import ensure_app_icon; print('Icona:', ensure_app_icon())"

ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"

mkdir -p "$ICON_DIR" "$BIN_DIR" "$APPS_DIR"
cp "$APP_DIR/static/app_icon.png" "$ICON_DIR/genshintrack.png"

echo "[3/4] Creazione comando di sistema '$BIN_DIR/genshintrack'..."
cat > "$BIN_DIR/genshintrack" <<EOF
#!/usr/bin/env bash
export GTK_THEME=Adwaita:dark
cd "$APP_DIR"
exec "$PYTHON_BIN" "$APP_DIR/desktop_app.py" "\$@"
EOF
chmod +x "$BIN_DIR/genshintrack"

echo "[4/4] Registrazione applicazione desktop nel menu di sistema..."
cat > "$APPS_DIR/genshintrack.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=GenshinTrack
GenericName=Genshin Impact Farming Tracker
Comment=Real-Time OCR Farming Tracker & In-Game Overlay per Genshin Impact (v7.2)
Exec=$BIN_DIR/genshintrack
Icon=$ICON_DIR/genshintrack.png
Terminal=false
Categories=Game;Utility;
StartupWMClass=genshintrack
Keywords=genshin;tracker;farming;ocr;overlay;
EOF
chmod +x "$APPS_DIR/genshintrack.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi

echo ""
echo "✅ Installazione completata con successo!"
echo "   • Puoi ora avviare 'GenshinTrack' direttamente dal tuo menu applicazioni (Rofi / Wofi / Launcher)"
echo "   • Oppure eseguendo il comando: ~/.local/bin/genshintrack"
echo ""
