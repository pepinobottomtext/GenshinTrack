#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_ARCHIVE="$(dirname "$APP_DIR")/GenshinTrack-Linux.tar.gz"
TMP_STAGE="/tmp/GenshinTrack-build-$$"

echo "========================================================"
echo "  📦 Creazione pacchetto portatile GenshinTrack-Linux   "
echo "========================================================"

rm -rf "$TMP_STAGE"
mkdir -p "$TMP_STAGE/GenshinTrack"

# Copia tutti i file del progetto escludendo dati personali (.venv, DB personale, roi_config.json, cache)
tar -C "$APP_DIR" \
    --exclude='.venv' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='genshin_tracker.db*' \
    --exclude='roi_config.json' \
    --exclude='debug_domain' \
    --exclude='dist' \
    --exclude='build' \
    --exclude='.git' \
    -cf - . | tar -C "$TMP_STAGE/GenshinTrack" -xf -

chmod +x "$TMP_STAGE/GenshinTrack/install.sh" "$TMP_STAGE/GenshinTrack/uninstall.sh"

tar -C "$TMP_STAGE" -czf "$OUT_ARCHIVE" GenshinTrack
rm -rf "$TMP_STAGE"

SIZE_HUMAN="$(du -h "$OUT_ARCHIVE" | cut -f1)"
echo ""
echo "✅ Pacchetto pronto per la condivisione:"
echo "   📁 File: $OUT_ARCHIVE ($SIZE_HUMAN)"
echo ""
echo "Cosa dovrà fare il tuo amico su Linux (KDE Plasma / Hyprland / GNOME):"
echo "   1. Estrarre l'archivio (tasto destro -> Estrai qui, oppure: tar -xzf GenshinTrack-Linux.tar.gz)"
echo "   2. Entrare nella cartella ed eseguire: ./install.sh"
echo "   3. Avviare 'GenshinTrack' dal menu applicazioni di KDE e cliccare '🎯 Calibra ROI' una sola volta!"
echo ""
