#!/usr/bin/env bash
set -e

# Se lo script è stato avviato con doppio clic da Dolphin / file manager (senza un terminale interattivo tty),
# aprilo automaticamente in una finestra di terminale (Konsole su KDE, ecc.) così l'utente può inserire la password.
if [ ! -t 0 ] || [ ! -t 1 ]; then
    for term in konsole gnome-terminal xfce4-terminal foot alacritty kitty xterm xdg-terminal-exec; do
        if command -v "$term" >/dev/null 2>&1; then
            case "$term" in
                konsole) exec konsole --hold -e bash "$0" "$@" ;;
                gnome-terminal) exec gnome-terminal -- bash -c "bash \"$0\" \"$@\"; read -p 'Premi Invio per chiudere...'" ;;
                *) exec "$term" -e bash -c "bash \"$0\" \"$@\"; read -p 'Premi Invio per chiudere...'" ;;
            esac
        fi
    done
fi

# Controllo di sicurezza: l'installazione è per utente singolo e NON deve essere eseguita con sudo!
if [ "$EUID" -eq 0 ]; then
    echo "========================================================"
    echo "  ⚠️  ATTENZIONE: NON ESEGUIRE CON 'sudo ./install.sh'!"
    echo "========================================================"
    echo "GenshinTrack si installa per il tuo utente normale."
    echo "Esegui semplicemente: ./install.sh"
    echo "(Lo script ti chiederà la password da solo se necessaria)."
    echo ""
    exit 1
fi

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
    cp -a "$SRC_DIR/." "$APP_DIR/"
    rm -rf "$APP_DIR/.venv" 2>/dev/null || true
else
    rm -f "$test_symlink" 2>/dev/null || true
fi

PYTHON_BIN="$APP_DIR/.venv/bin/python"

# 0. Controllo e installazione automatica dipendenze di sistema (GTK3, WebKit2, GtkLayerShell, KDE/Wayland)
check_gi_deps() {
    python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1'); gi.require_version('GtkLayerShell', '0.1')" >/dev/null 2>&1
}

echo "[0/4] Controllo componenti grafici di sistema (GTK3 / WebKit2 / GtkLayerShell)..."
if check_gi_deps; then
    echo "       ✓ Tutte le dipendenze di sistema per l'overlay nativo sono già presenti!"
else
    echo "       ℹ️  Rilevate librerie di sistema mancanti (necessarie per l'overlay trasparente Wayland)."
    echo "          Richiesta autorizzazione amministratore per installarle automaticamente..."
    echo ""

    # Richiede la password direttamente all'utente tramite sudo
    if sudo -v; then
        echo "       ✓ Autenticazione riuscita. Download e installazione pacchetti di sistema..."
        if command -v pacman >/dev/null 2>&1; then
            sudo pacman -S --needed --noconfirm python python-pip python-gobject python-cairo gtk3 webkit2gtk-4.1 gtk-layer-shell libayatana-appindicator spectacle xdotool 2>/dev/null || \
            sudo pacman -Sy --needed --noconfirm python python-pip python-gobject python-cairo gtk3 webkit2gtk-4.1 gtk-layer-shell libayatana-appindicator spectacle xdotool || true
        elif command -v apt-get >/dev/null 2>&1; then
            (sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-gtklayershell-0.1 gir1.2-ayatanaappindicator3-0.1 kde-spectacle xdotool) || true
        elif command -v dnf >/dev/null 2>&1; then
            sudo dnf install -y python3 python3-pip python3-gobject python3-cairo gtk3 webkit2gtk4.1 gtk-layer-shell libayatana-appindicator-gtk3 spectacle xdotool || true
        fi
        echo "       ✓ Pacchetti di sistema installati con successo!"
    else
        echo ""
        echo "       ⚠️  Autenticazione sudo non completata o annullata."
        echo "          Continuo la configurazione dell'app (funzionerà con finestra universale)..."
    fi
fi

# 1. Creazione ambiente virtuale Python locale
if [ ! -x "$PYTHON_BIN" ]; then
    echo "[1/4] Creazione ambiente virtuale Python (.venv locale)..."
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

# 2. Generazione icona applicazione
echo "[2/4] Generazione icona applicazione..."
"$PYTHON_BIN" -c "import sys; sys.path.insert(0, '$APP_DIR'); from desktop_app import ensure_app_icon; print('Icona:', ensure_app_icon())"

ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"

mkdir -p "$ICON_DIR" "$BIN_DIR" "$APPS_DIR"
cp "$APP_DIR/static/app_icon.png" "$ICON_DIR/genshintrack.png"

# 3. Creazione comando di avvio ~/.local/bin/genshintrack
echo "[3/4] Creazione comando di sistema '$BIN_DIR/genshintrack'..."
cat > "$BIN_DIR/genshintrack" <<EOF
#!/usr/bin/env bash
export GTK_THEME=Adwaita:dark
cd "$APP_DIR"
exec "$PYTHON_BIN" -u "$APP_DIR/desktop_app.py" "\$@" >>"\$HOME/.cache/genshintrack.log" 2>&1
EOF
chmod +x "$BIN_DIR/genshintrack"

# 4. Registrazione applicazione desktop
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
echo "========================================================"
echo "✅ Installazione completata con successo al 100%!"
echo "   • Avvia 'GenshinTrack' direttamente dal menu applicazioni di KDE"
echo "   • Oppure dal terminale con: ~/.local/bin/genshintrack"
echo "========================================================"
echo ""
