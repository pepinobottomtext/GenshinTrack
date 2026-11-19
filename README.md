<div align="center">

<img src="static/app_icon.png" alt="GenshinTrack Logo" width="115" />

# ✦ GenshinTrack ✦
### Real-Time OCR Farming Tracker & In-Game HUD Overlay for *Genshin Impact*

[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20macOS-blue?style=for-the-badge)](#-installation--quick-start)
[![Genshin Version](https://img.shields.io/badge/Genshin%20Impact-v7.2%2B%20(Auto--Sync)-d3bc8e?style=for-the-badge)](#-5-auto-sync-for-new-patches--custom-charactersweapons)
[![Bilingual OCR](https://img.shields.io/badge/OCR-English%20%2B%20Italian-7cd992?style=for-the-badge)](#-1-real-time-automatic-loot-detection-100-safe)
[![AI Built](https://img.shields.io/badge/Built%20with-AI%20Assistance-a855f7?style=for-the-badge)](#-built-with-artificial-intelligence)

**GenshinTrack** is a cross-platform desktop application (**Linux**, **Windows**, **macOS**) that watches your screen in real time while you play *Genshin Impact*, automatically recognizes collected materials using **Computer Vision & OCR** (without reading game memory or injecting anything into the game process), and updates a **transparent, click-through In-Game HUD Overlay**.

<br />

<img src="docs/screenshots/hud_bar_closeup.png" alt="GenshinTrack In-Game HUD Bar" width="92%" />

</div>

---

## 📸 In-Game Preview

<div align="center">
  <img src="docs/screenshots/ingame_hud_overlay.jpg" alt="In-Game HUD Overlay" width="96%" />
  <p><em>The In-Game HUD Overlay anchored in the dead zone at the top center of the screen: it groups materials by family, displays rarity-colored counters (1★–5★), and calculates live 3→1 Alchemy crafting bonuses (<code>⚗+N</code>).</em></p>
</div>

<table align="center">
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/world_boss_loot.jpg" alt="Overworld and World Boss Drop Detection" width="100%" />
      <br />
      <b>1. Overworld, Mob & World Boss Drops</b><br />
      <sub>Tracks loot banners on the left side of the screen (both white 1★–3★ drops and purple 4★ World Boss ascension materials), even during rapid <code>F</code>-spam pickups.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/domain_popup.jpg" alt="Domain and Weekly Boss Popup Detection" width="100%" />
      <br />
      <b>2. Domains & Weekly Boss Popups</b><br />
      <sub>Automatically detects the central <i>"Obtained"</i> reward screen in Domains and Weekly Bosses, reading the material name and quantity directly under each card.</sub>
    </td>
  </tr>
</table>

---

## ✨ Key Features

### 🎯 1. Real-Time Automatic Loot Detection (100% Safe)
* **Simultaneous Bilingual OCR (`English` + `Italian`)**: switch freely between English and Italian in-game text (e.g., for story quests) without changing any setting—both names map to the same canonical material ID.
* **Triple Detection Engine**:
  * **Overworld & Mob Drops**: segments and tracks scrolling pickup rows on the left side of the screen (`× 2`, `× 5`, etc.) using a normalized ink-mask cache (`0.03 ms` lookup) for **zero FPS drops**.
  * **World Bosses (4★ Purple Materials)**: dedicated HSV color-channel filter that isolates purple/lilac 4★ material names from the left loot list while stripping solid icon borders.
  * **Domains & Weekly Bosses**: center-screen scanner that validates the *"Obtained"* reward header (supporting both 4–8 card Domain popups and 11-card horizontal Weekly Boss popups) while ignoring Mora, EXP, and Artifacts.

### ⚗️ 2. Live `3 → 1` Alchemy Conversion & Quick Consume (`⚡`)
* **Live Alchemy Surplus (`⚗+N`)**: automatically groups multi-rarity materials into families (Mob Drops `1★/2★/3★`, Talent Books `2★/3★/4★`, Weapon Ascension Materials `2★/3★/4★/5★`). Any surplus of lower-tier materials beyond what you need for that tier is automatically projected as craftable higher-tier pieces (`3 → 1`), highlighting the HUD pill in emerald green as soon as the entire family can be completed at the Crafting Bench.
* **1-Click Crafting & Ascension**:
  * **`⚗️ +N Craft` button**: applies the `3 → 1` conversion directly in the database to match your in-game crafting.
  * **`⚡ Consume` buttons** (per single material, completed goals only, or full character/weapon) + **`From Current Level/Talents → To Target`** calculator to automatically deduct spent materials from your inventory when you ascend in-game.

### 🎒 3. Automated Inventory Scanner (`B`) & UID Showcase Import
<div align="center">
  <img src="docs/screenshots/bag_scanner_ui.jpg" alt="Automated Backpack Scanner" width="62%" />
</div>

* **🤖 Auto-Click Backpack Scanner**: open your Inventory (`B`) in Genshin Impact and start the scanner; GenshinTrack takes control of the mouse, clicks through each visible card in sequence (with multi-page auto-scrolling and an **instant Failsafe** the moment you move your mouse manually), reads the exact item name on the right panel + the quantity under the card, and syncs your database and HUD live.
* **🔍 Manual Click Listener & 📸 1-Click Grid Snapshot**: sync any material simply by clicking on it in your backpack.
* **🆔 UID Showcase Import (`Enka.Network`) & `.JSON` (`GOOD` Format)**: import characters directly from your in-game profile showcase via UID, or import/export `.json` files compatible with the GOOD standard (*Inventory Kamera*, *Seelie*, *Paimon.moe*).

### 🎛️ 4. Fully Customizable In-Game HUD Overlay
* **100% Click-Through & Always-on-Top**:
  * On **Linux Wayland** (*Hyprland, Sway, KDE Plasma KWin*), it uses the native `wlr-layer-shell` (`GtkLayerShell`) protocol on the `OVERLAY` layer.
  * On **Windows, macOS, and Linux X11**, it uses native `WS_EX_LAYERED | WS_EX_TRANSPARENT` window flags.
* **Live Pixel-Level Customization**:
  * **8 Anchor Points** (*Top Center, Top Left/Right, Bottom Center/Left/Right, Center Left/Right*) + real-time `X` and `Y` pixel offset sliders.
  * **Visibility Modes**: `Always Visible`, `Auto-Hide (2–30s)` (pops up only when you collect a material and fades out automatically), or `Hidden`.
  * Switch between **Horizontal Bar** or **Vertical Column**, **Grouped by Family** or **Individual Materials**, **UI Scale (`60%–180%`)**, **Background Opacity (`0%–100%`)**, and automatic hiding of completed (`100%`) materials.

### 🔄 5. Auto-Sync for New Patches + Custom Characters/Weapons
* **Automatic Patch Sync on Startup**: queries the live *Project Amber / Yatta* API in the background to automatically add newly released Characters, 5★ Weapons, Materials, and icons as soon as new Genshin Impact versions go live.
* **Visual Builder for Custom Characters & 5★ Weapons**: create custom farming presets for unreleased/upcoming characters or weapons by picking material families from an icon grid with automatic level (`1 → 90`) and talent (`1 → 10`) scaling.

---

## 🚀 Installation & Quick Start

### 🐧 Linux (Standalone AppImage — Zero Dependencies)
No Python installation, no `sudo`, and no terminal required:
1. Download **`GenshinTrack-x86_64.AppImage`** from the [Releases](../../releases) page (or build it locally with `./build_appimage.sh`).
2. *Right-click* the file → **Properties** → **Permissions** → check **"Allow executing file as program"** (or run `chmod +x GenshinTrack-x86_64.AppImage`).
3. **Double-click** `GenshinTrack-x86_64.AppImage`!
   *(On first launch, it also registers a **GenshinTrack** shortcut in your system's Application Launcher / Start Menu).*

### 🪟 Windows (Portable `.exe`)
1. Download **`GenshinTrack-Portable.exe`** (or the `GenshinTrack-Windows-x64` zip bundle) from the [Releases](../../releases) page.
2. **Double-click** `GenshinTrack-Portable.exe`.
3. Make sure Genshin Impact is running in **Borderless Windowed** mode (the default fullscreen mode in Genshin) so the HUD Overlay stays visible above the game.

### 🎯 First-Time ROI Calibration (10 seconds)
On your first launch, click the **`🎯 Calibra ROI`** button in the top bar of the app and drag a rectangle with your mouse around the area on the left side of your screen where item pickup notifications appear in Genshin Impact.

---

## 🛠️ Building from Source

```bash
# Clone the repository
git clone https://github.com/YOUR-USERNAME/GenshinTrack.git
cd GenshinTrack

# --- Linux (Local desktop installation) ---
./install.sh

# --- Linux (Build standalone zero-dependency GenshinTrack-x86_64.AppImage) ---
./build_appimage.sh

# --- Windows (Build GenshinTrack-Portable.exe with PyInstaller) ---
packaging\build_windows.bat

# --- macOS (Build GenshinTrack.app bundle) ---
./packaging/build_macos.sh
```

> This repository also includes a **GitHub Actions** workflow ([`.github/workflows/release.yml`](.github/workflows/release.yml)) that automatically builds standalone executables for **Windows (`.exe`)**, **Linux**, and **macOS**.

---

## 🤖 Built with Artificial Intelligence

This project was designed, architected, developed, and optimized **entirely through the use of Artificial Intelligence** (**Antigravity AI Coding Agent**), via iterative pair-programming sessions, real-time in-game frame analysis, Computer Vision/OCR pipeline tuning, and cross-platform packaging.

---

## ⚠️ Disclaimer

**GenshinTrack** is not affiliated with or endorsed by *HoYoverse / Cognosphere*.  
This application works **exclusively via visual screen capture (Screen Capture + OCR)**: it does not read or modify game memory, does not intercept network traffic, and does not alter any *Genshin Impact* game files.
