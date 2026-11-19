<div align="center">

<img src="static/app_icon.png" alt="GenshinTrack Logo" width="115" />

# ✦ GenshinTrack ✦
### Real-Time OCR Farming Tracker & In-Game HUD Overlay per *Genshin Impact*

[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20macOS-blue?style=for-the-badge)](#)
[![Genshin Version](https://img.shields.io/badge/Genshin%20Impact-v7.2%2B%20(Auto--Sync)-d3bc8e?style=for-the-badge)](#)
[![Bilingual OCR](https://img.shields.io/badge/OCR-English%20%2B%20Italiano-7cd992?style=for-the-badge)](#)
[![AI Built](https://img.shields.io/badge/Built%20with-AI%20Assistance-a855f7?style=for-the-badge)](#-sviluppato-con-lintelligenza-artificiale)

**GenshinTrack** è un'applicazione desktop multipiattaforma (**Linux**, **Windows**, **macOS**) che osserva lo schermo in tempo reale mentre giochi a *Genshin Impact*, riconosce automaticamente i materiali raccolti tramite **Computer Vision & OCR** (senza iniettare nulla nel processo di gioco né leggere la memoria) e aggiorna un **HUD Overlay in-game trasparente e click-through**.

<br />

<img src="docs/screenshots/hud_bar_closeup.png" alt="GenshinTrack In-Game HUD Bar" width="92%" />

</div>

---

## 📸 Anteprima In-Game

<div align="center">
  <img src="docs/screenshots/ingame_hud_overlay.jpg" alt="In-Game HUD Overlay" width="96%" />
  <p><em>L'HUD Overlay in-game posizionato nella zona libera superiore dello schermo: raggruppa i materiali per famiglia, mostra il progresso colorato per rarità (1★–5★) e calcola in tempo reale il bonus di conversione alchemica 3→1 (<code>⚗+N</code>).</em></p>
</div>

<table align="center">
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/world_boss_loot.jpg" alt="Riconoscimento Drop Overworld e World Boss" width="100%" />
      <br />
      <b>1. Raccolta Overworld, Mob & World Boss</b><br />
      <sub>Riconosce i drop nella lista a sinistra (sia bianchi 1★–3★ sia viola 4★ dei Boss del Mondo) anche durante raccolte rapide (spam di <code>F</code>).</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/domain_popup.jpg" alt="Riconoscimento Domini e Boss Settimanali" width="100%" />
      <br />
      <b>2. Popup Domini & Boss Settimanali</b><br />
      <sub>Rileva automaticamente la schermata centrale <i>"Obtained / Ottenuto"</i> di Domini e Weekly Boss, leggendo nome e quantità sotto ogni card.</sub>
    </td>
  </tr>
</table>

---

## ✨ Caratteristiche Principali

### 🎯 1. Riconoscimento Automatico in Tempo Reale (100% Safe, Zero Memory Reading)
* **OCR Bilingue Simultaneo (`Inglese` + `Italiano`)**: puoi passare liberamente dalla lingua inglese a quella italiana in gioco (es. per seguire la storia) senza cambiare alcuna impostazione; entrambi i nomi aggiornano lo stesso materiale.
* **Triplo Motore di Rilevamento**:
  * **Drop Overworld & Mob**: legge la lista di raccolta a sinistra tracciando lo scorrimento verticale delle righe e le quantità (`× 2`, `× 5`, ecc.) con cache su maschera d'inchiostro (`0.03 ms`) per **zero impatto sugli FPS**.
  * **World Boss (Materiali 4★ Viola)**: filtro cromatico HSV dedicato che isola i caratteri viola/lilla dei materiali d'ascensione boss dalla lista a sinistra.
  * **Domini & Weekly Boss**: scanner centrale che riconosce la schermata *"Obtained"* (sia da 4–8 card nei Domini sia fino a 11 card nei Boss Settimanali) ignorando Mora, EXP e Artefatti.

### ⚗️ 2. Calcolo Conversione Alchemica `3 → 1` & Consumo Rapido (`⚡`)
* **Surplus Alchemico Live (`⚗+N`)**: raggruppa automaticamente i materiali per famiglia (Drop Mob `1★/2★/3★`, Libri Talenti `2★/3★/4★`, Materiali Armi `2★/3★/4★/5★`). Se possiedi un surplus di rarità inferiore oltre la quota richiesta, calcola quanti pezzi del tier superiore puoi già craftare al Banco dell'Alchimia e illumina la pillola di verde smeraldo quando la famiglia è completabile tramite crafting.
* **Crafting & Ascensione in 1 Click**:
  * Bottone **`⚗️ +N Crafta`** per applicare nel database la conversione `3 → 1` eseguita in gioco.
  * Bottone **`⚡ Consuma`** (per singolo materiale, solo completati o intero personaggio/arma) e calcolatore **`Da Livello/Talenti Attuali → A Obiettivo`** per sottrarre automaticamente dall'inventario i materiali spesi quando ascendi in gioco.

### 🎒 3. Scanner Automatico Zaino (`B`) & Importazione UID
<div align="center">
  <img src="docs/screenshots/bag_scanner_ui.jpg" alt="Scanner Automatico Zaino" width="62%" />
</div>

* **🤖 Auto-Click Zaino**: apri lo Zaino (`B`) in Genshin Impact e avvia lo scanner; il programma muove il cursore e clicca autonomamente in sequenza sulle card visibili (con auto-scroll multipagina e **Failsafe istantaneo** appena tocchi il mouse), leggendo il nome esatto nel pannello destro e la quantità sotto la card per riallineare l'intero inventario in pochi secondi.
* **🔍 Ascolto Click Manuali & 📸 Snapshot Griglia 1-Click**: sincronizza qualsiasi materiale semplicemente cliccandoci sopra nello zaino.
* **🆔 Importazione Vetrina da UID (`Enka.Network`) & JSON (`GOOD`)**: importa i personaggi dalla tua vetrina in gioco tramite UID o carica/esporta file `.json` compatibili con lo standard GOOD (*Inventory Kamera*, *Seelie*, *Paimon.moe*).

### 🎛️ 4. In-Game HUD Overlay Completamente Personalizzabile
* **100% Click-Through & Always-on-Top**:
  * Su **Linux Wayland** (*Hyprland, Sway, KDE Plasma KWin*) sfrutta il protocollo nativo `wlr-layer-shell` (`GtkLayerShell`) sul layer `OVERLAY`.
  * Su **Windows, macOS e Linux X11** sfrutta le API native `WS_EX_LAYERED | WS_EX_TRANSPARENT`.
* **Personalizzazione Live al Pixel**:
  * **8 punti di ancoraggio** (*Alto Centro, Alto Sinistra/Destra, Basso Centro/Sinistra/Destra, Lato SX/DX*) + slider di offset `X` e `Y`.
  * **Modalità `Sempre Visibile`, `Auto-Hide (2–30s)`** (compare solo quando raccogli un materiale e poi scompare) o `Nascosto`.
  * Scelta tra **Barra Orizzontale** o **Colonna Verticale**, raggruppamento **Per Famiglia** o **Materiali Singoli**, **Scala (`60%–180%`)**, **Opacità Sfondo (`0%–100%`)** e rimozione automatica dei materiali che hanno raggiunto il 100%.

### 🔄 5. Auto-Sync Automatico Nuove Patch + Personaggi/Armi 5★ Custom
* **Auto-Sync all'avvio**: interroga in background le API di *Project Amber / Yatta* (`EN` + `IT`) per scaricare automaticamente nuovi Personaggi, nuove Armi 5★, nuovi Materiali e relative icone non appena escono nuove versioni di Genshin Impact.
* **Visual Builder per PG & Armi 5★ Custom**: permette di creare preset personalizzati per personaggi o armi non ancora rilasciati scegliendo le famiglie di materiali da una griglia visuale con calcolo automatico delle quantità per livello (`1 → 90`) e talenti (`1 → 10`).

---

## 🚀 Installazione & Avvio

### 🐧 Linux (AppImage Standalone — Zero Dipendenze)
Non serve installare Python, né usare `sudo` o il terminale:
1. Scarica **`GenshinTrack-x86_64.AppImage`** dalla sezione [Releases](../../releases) (o digitalo/generalo con `./build_appimage.sh`).
2. Fai *Tasto Destro* sul file → **Proprietà** → **Permessi** → spunta **"Consenti l'esecuzione del file come programma"** (oppure `chmod +x GenshinTrack-x86_64.AppImage`).
3. Fai **Doppio Clic** su `GenshinTrack-x86_64.AppImage`!
   *(Al primo avvio l'app si registra automaticamente anche nel menu Start / Application Launcher del tuo Desktop Environment).*

### 🪟 Windows (`.exe` Portatile)
1. Scarica **`GenshinTrack-Portable.exe`** (o lo zip `GenshinTrack-Windows-x64`) dalla sezione [Releases](../../releases).
2. Fai **Doppio Clic** su `GenshinTrack-Portable.exe`.
3. In gioco assicurati che Genshin Impact sia in modalità **Finestra Senza Bordi (Borderless Windowed)** così l'HUD Overlay rimane visibile sopra il gioco.

### 🎯 Prima Calibrazione (10 secondi)
Alla prima apertura clicca sul pulsante **`🎯 Calibra ROI`** nella barra in alto dell'app e trascina col mouse un rettangolo attorno alla zona a sinistra dello schermo dove compaiono le notifiche dei materiali raccolti in Genshin Impact.

---

## 🛠️ Compilazione da Sorgente

```bash
# Clona il repository
git clone https://github.com/TUO-USERNAME/GenshinTrack.git
cd GenshinTrack

# --- Su Linux (Installazione locale nel menu di sistema) ---
./install.sh

# --- Su Linux (Generazione singolo file GenshinTrack-x86_64.AppImage) ---
./build_appimage.sh

# --- Su Windows (Generazione GenshinTrack-Portable.exe con PyInstaller) ---
packaging\build_windows.bat

# --- Su macOS (Generazione GenshinTrack.app) ---
./packaging/build_macos.sh
```

> Il repository include anche un workflow **GitHub Actions** ([`.github/workflows/release.yml`](.github/workflows/release.yml)) che compila automaticamente gli eseguibili per **Windows (`.exe`)**, **Linux** e **macOS** a ogni push o avvio manuale.

---

## 🤖 Sviluppato con l'Intelligenza Artificiale

Questo progetto è stato ideato, progettato, sviluppato e ottimizzato **interamente tramite l'utilizzo dell'Intelligenza Artificiale** (**Antigravity AI Coding Agent**), attraverso sessioni iterative di pair-programming, analisi in tempo reale dei frame di gioco, tuning degli algoritmi di Computer Vision/OCR e packaging multipiattaforma.

---

## ⚠️ Disclaimer

**GenshinTrack** non è affiliato né approvato da *HoYoverse / Cognosphere*.  
L'applicazione funziona **esclusivamente tramite cattura visiva dello schermo (Screen Capture + OCR)**: non legge né modifica la memoria del gioco, non intercetta pacchetti di rete e non altera alcun file di *Genshin Impact*.
