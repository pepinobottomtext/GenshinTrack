#!/usr/bin/env bash
set -e

echo "Rimozione collegamento di sistema GenshinTrack..."
rm -f "$HOME/.local/bin/genshintrack"
rm -f "$HOME/.local/share/applications/genshintrack.desktop"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/genshintrack.png"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

echo "✅ Disinstallazione completata (i tuoi dati in genshin_tracker.db sono stati preservati)."
