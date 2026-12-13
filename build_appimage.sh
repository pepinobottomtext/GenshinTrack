#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${GENSHINTRACK_OUT_DIR:-$(dirname "$APP_DIR")}"
mkdir -p "$OUT_DIR"
OUT_APPIMAGE="$OUT_DIR/GenshinTrack-x86_64.AppImage"
OUT_PORTABLE_TAR="$OUT_DIR/GenshinTrack-Linux.tar.gz"
STAGE_DIR="/tmp/GenshinTrack-AppDir-$$"
BUNDLE_DIR="$STAGE_DIR/GenshinTrack"
RUST_BIN="$APP_DIR/genshintrack-rs/target/release/genshintrack-rs"

echo "=================================================================="
echo "  🚀 Creazione GenshinTrack-x86_64.AppImage (Native Rust GUI)     "
echo "=================================================================="

# 0. Compila la GUI nativa Rust se non già compilata (o se --rebuild-rust è passato)
if [ ! -x "$RUST_BIN" ] || [ "$1" = "--rebuild-rust" ]; then
    echo "[0/6] Compilazione GUI nativa Rust (genshintrack-rs --release)..."
    (cd "$APP_DIR/genshintrack-rs" && cargo build --release)
fi

if [ ! -x "$RUST_BIN" ]; then
    echo "❌ Errore: binario Rust non trovato in $RUST_BIN"
    exit 1
fi

# Se .venv non esiste ancora (es. su GitHub Actions CI), crealo al volo con uv
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
    echo "[0/6] Preparazione ambiente Python 3.12 standalone per OCR + HUD..."
    if ! command -v uv >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
        export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    fi
    uv python install 3.12
    uv venv "$APP_DIR/.venv" --python 3.12
    uv pip install --python "$APP_DIR/.venv/bin/python" \
        fastapi "uvicorn[standard]" websockets opencv-python numpy \
        rapidfuzz rapidocr-onnxruntime mss pillow pycairo PyGObject
fi

rm -rf "$STAGE_DIR"
mkdir -p "$BUNDLE_DIR/bin" "$BUNDLE_DIR/app" "$BUNDLE_DIR/python" "$BUNDLE_DIR/native/lib" "$BUNDLE_DIR/native/bin" "$BUNDLE_DIR/native/girepository-1.0"

# 1. Copia il codice sorgente OCR/HUD e gli asset dell'app (escludendo DB personale, roi_config.json, .venv, target Rust)
echo "[1/6] Copia backend OCR, overlay HUD, icone e catalogo v7.3 (con Gemme Elementali)..."
tar -C "$APP_DIR" \
    --exclude='.venv' \
    --exclude='genshintrack-rs' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='genshin_tracker.db*' \
    --exclude='roi_config.json' \
    --exclude='debug_domain' \
    --exclude='dist' \
    --exclude='build' \
    --exclude='.git' \
    --exclude='genshintracker_chat.md' \
    -cf - . | tar -C "$BUNDLE_DIR/app" -xf -

# 2. Inclusione binario nativo Rust (GUI GPU eframe/egui)
echo "[2/6] Inclusione binario nativo Rust ($RUST_BIN)..."
cp -L "$RUST_BIN" "$BUNDLE_DIR/bin/genshintrack-rs"
chmod +x "$BUNDLE_DIR/bin/genshintrack-rs"
strip --strip-unneeded "$BUNDLE_DIR/bin/genshintrack-rs" 2>/dev/null || true

# 3. Copia l'interprete Python 3.12 standalone (usato dal demone OCR & HUD overlay)
UV_PYTHON_DIR="$(dirname "$(dirname "$(readlink -f "$APP_DIR/.venv/bin/python")")")"
echo "[3/6] Inclusione interprete Python 3.12 standalone ($UV_PYTHON_DIR)..."
cp -a "$UV_PYTHON_DIR/bin" "$BUNDLE_DIR/python/"
cp -a "$UV_PYTHON_DIR/lib" "$BUNDLE_DIR/python/"

# Rimuovi file non necessari dalla stdlib Python (test suite, static libs, ecc.) per risparmiare spazio
rm -rf "$BUNDLE_DIR/python/lib/python3.12/test" \
       "$BUNDLE_DIR/python/lib/python3.12/idlelib" \
       "$BUNDLE_DIR/python/lib/python3.12/turtledemo" \
       "$BUNDLE_DIR/python/lib/python3.12/config-"* \
       "$BUNDLE_DIR/python/lib/"*.a 2>/dev/null || true

# 4. Copia tutti i pacchetti Python dal .venv dentro il site-packages del Python standalone
echo "[4/6] Inclusione librerie Python OCR/HUD (FastAPI, RapidOCR, OpenCV, PyGObject, Cairo)..."
SITE_PKGS="$BUNDLE_DIR/python/lib/python3.12/site-packages"
cp -a "$APP_DIR/.venv/lib/python3.12/site-packages/." "$SITE_PKGS/"
find "$BUNDLE_DIR/python" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# Strip dei simboli di debug dalle librerie .so non strippate in site-packages per ridurre il peso
find "$SITE_PKGS" -name "*.so*" -type f -exec strip --strip-unneeded {} + 2>/dev/null || true

# 5. Inclusione librerie native di sistema (sia layout Arch /usr/lib sia Ubuntu/Debian /usr/lib/x86_64-linux-gnu)
echo "[5/6] Inclusione librerie native (GtkLayerShell, GI, AppIndicator, grim, slurp, xdotool)..."
for lib_dir in /usr/lib /usr/lib64 /usr/lib/x86_64-linux-gnu; do
    [ -d "$lib_dir" ] || continue
    for lib_name in \
        libgirepository-2.0.so* \
        libgirepository-1.0.so* \
        libgtk-layer-shell.so* \
        libayatana-appindicator3.so* \
        libayatana-indicator3.so* \
        libayatana-ido3-0.4.so* \
        libdbusmenu-gtk3.so* \
        libdbusmenu-glib.so* \
        libxdo.so* \
        libXtst.so* \
        libffi.so*; do
        for f in "$lib_dir"/$lib_name; do
            if [ -e "$f" ]; then
                cp -a "$f" "$BUNDLE_DIR/native/lib/" 2>/dev/null || true
            fi
        done
    done
done

for bin_tool in grim slurp xdotool; do
    if command -v "$bin_tool" >/dev/null 2>&1; then
        cp -L "$(command -v "$bin_tool")" "$BUNDLE_DIR/native/bin/$bin_tool"
        chmod +x "$BUNDLE_DIR/native/bin/$bin_tool"
    fi
done

for gi_dir in /usr/lib/girepository-1.0 /usr/lib64/girepository-1.0 /usr/lib/x86_64-linux-gnu/girepository-1.0; do
    if [ -d "$gi_dir" ]; then
        cp -a "$gi_dir"/*.typelib "$BUNDLE_DIR/native/girepository-1.0/" 2>/dev/null || true
    fi
done

# Crea il launcher interno AppRun (avvia direttamente la GUI nativa Rust!)
cat > "$BUNDLE_DIR/AppRun" <<'APPRUN_EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

export GENSHINTRACK_APP_DIR="$HERE/app"
export GENSHINTRACK_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/GenshinTrack"
export GENSHINTRACK_PYTHON="$HERE/python/bin/python3"
mkdir -p "$GENSHINTRACK_DATA_DIR" "$HOME/.cache"

export PATH="$HERE/bin:$HERE/python/bin:$HERE/native/bin:$PATH"
export PYTHONHOME="$HERE/python"
export PYTHONPATH="$HERE/app"
export GTK_THEME=Adwaita:dark

# Usa le librerie di sistema se presenti, altrimenti usa automaticamente quelle incluse nel pacchetto
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}/usr/lib:/usr/lib64:/usr/lib/x86_64-linux-gnu:$HERE/python/lib:$HERE/native/lib"

for gi_dir in /usr/lib/girepository-1.0 /usr/lib64/girepository-1.0 /usr/lib/x86_64-linux-gnu/girepository-1.0; do
    if [ -d "$gi_dir" ]; then
        GI_TYPELIB_PATH="${GI_TYPELIB_PATH:+$GI_TYPELIB_PATH:}$gi_dir"
    fi
done
export GI_TYPELIB_PATH="${GI_TYPELIB_PATH:+$GI_TYPELIB_PATH:}$HERE/native/girepository-1.0"

# Registra automaticamente l'icona nel menu applicazioni al primo avvio
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
APPS_DIR="$HOME/.local/share/applications"
mkdir -p "$ICON_DIR" "$APPS_DIR"
if [ -f "$HERE/app/static/app_icon.png" ]; then
    cp -f "$HERE/app/static/app_icon.png" "$ICON_DIR/genshintrack.png" 2>/dev/null || true
fi

LAUNCHER_PATH="${GENSHINTRACK_APPIMAGE_PATH:-$HERE/AppRun}"
cat > "$APPS_DIR/genshintrack.desktop" <<DESKTOP_EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=GenshinTrack
GenericName=Genshin Impact Farming Tracker (Native Rust)
Comment=Real-Time OCR Farming Tracker & In-Game Overlay per Genshin Impact (Native Rust v7.3)
Exec="$LAUNCHER_PATH"
Icon=$ICON_DIR/genshintrack.png
Terminal=false
Categories=Game;Utility;
StartupWMClass=GenshinTrack
Keywords=genshin;tracker;farming;ocr;overlay;rust;
DESKTOP_EOF
chmod +x "$APPS_DIR/genshintrack.desktop" 2>/dev/null || true

cd "$HERE/app"
exec "$HERE/bin/genshintrack-rs" "$@"
APPRUN_EOF
chmod +x "$BUNDLE_DIR/AppRun"

# 6. Impacchetta in un singolo eseguibile auto-estraente GenshinTrack-x86_64.AppImage (Zstandard)
echo "[6/6] Compressione in singolo eseguibile '$OUT_APPIMAGE'..."
rm -f "$OUT_APPIMAGE" "$OUT_PORTABLE_TAR"
PAYLOAD_TAR="/tmp/GenshinTrack-payload-$$.tar.zst"
tar -C "$STAGE_DIR" -I "zstd -T0 -9" -cf "$PAYLOAD_TAR" GenshinTrack

cat > "$OUT_APPIMAGE" <<'HEADER_EOF'
#!/usr/bin/env bash
set -e

APP_VERSION="7.3.0-rust"
BASE_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/GenshinTrack"
RUNTIME_DIR="$BASE_DATA_DIR/runtime-$APP_VERSION"
SELF_PATH="$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")"

if [ "$1" = "--reset-runtime" ]; then
    rm -rf "$RUNTIME_DIR"
    shift
fi

if [ ! -x "$RUNTIME_DIR/GenshinTrack/AppRun" ] || [ ! -x "$RUNTIME_DIR/GenshinTrack/bin/genshintrack-rs" ]; then
    echo "✦ [GenshinTrack Rust] Preparazione primo avvio (estrazione runtime autonomo in $RUNTIME_DIR)..."
    # Rimuove eventuali runtime vecchi (es. versione Python 7.2.x) per liberare spazio
    rm -rf "$BASE_DATA_DIR"/runtime-* 2>/dev/null || true
    mkdir -p "$RUNTIME_DIR"
    ARCHIVE_LINE="$(awk '/^__ARCHIVE_BELOW__$/ {print NR + 1; exit 0; }' "$SELF_PATH")"
    if command -v zstd >/dev/null 2>&1; then
        tail -n +"$ARCHIVE_LINE" "$SELF_PATH" | zstd -d | tar -C "$RUNTIME_DIR" -xf -
    else
        tail -n +"$ARCHIVE_LINE" "$SELF_PATH" | tar -C "$RUNTIME_DIR" --zstd -xf -
    fi
    echo "✦ [GenshinTrack Rust] Pronto! Avvio GUI nativa Rust..."
fi

export GENSHINTRACK_APPIMAGE_PATH="$SELF_PATH"
exec "$RUNTIME_DIR/GenshinTrack/AppRun" "$@"
exit 0
__ARCHIVE_BELOW__
HEADER_EOF

cat "$PAYLOAD_TAR" >> "$OUT_APPIMAGE"
chmod +x "$OUT_APPIMAGE"

# Aggiorna anche GenshinTrack-Linux.tar.gz contenente direttamente l'AppImage pronto all'uso
tar -C "$OUT_DIR" -czf "$OUT_PORTABLE_TAR" "$(basename "$OUT_APPIMAGE")"

rm -rf "$STAGE_DIR" "$PAYLOAD_TAR"

SIZE_APPIMAGE="$(du -h "$OUT_APPIMAGE" | cut -f1)"
echo ""
echo "=================================================================="
echo "✅ AppImage Standalone (Native Rust) creato con successo!"
echo "   📦 File singolo: $OUT_APPIMAGE ($SIZE_APPIMAGE)"
echo "   📦 Archivio:     $OUT_PORTABLE_TAR"
echo "=================================================================="
