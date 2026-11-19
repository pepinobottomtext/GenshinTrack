"""
Applicazione Desktop Nativa Cross-Platform per GenshinTrack (Linux, Windows, macOS).

Funzionamento:
  - Single-Instance intelligente: se l'app è già attiva in background/tray, riapre la finestra esistente.
  - Avvia in automatico il Backend FastAPI + OCR Worker e l'Overlay HUD In-Game.
  - Su Linux usa una finestra nativa GTK3 + WebKit2 con System Tray (AppIndicator3) su Wayland/Hyprland.
  - Su Windows e macOS usa una finestra nativa pywebview (EdgeWebView2 / Cocoa WebKit).
"""
import argparse
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Any, Optional

import cv2
import numpy as np
import uvicorn

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
ICON_PATH = os.path.join(BASE_DIR, "static", "app_icon.png")

if sys.platform == "win32":
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware su Windows 10/11 (1440p/4K)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def ensure_app_icon() -> str:
    """Genera l'icona ufficiale 256x256 di GenshinTrack se non ancora presente."""
    os.makedirs(os.path.dirname(ICON_PATH), exist_ok=True)
    if os.path.exists(ICON_PATH) and os.path.getsize(ICON_PATH) > 500:
        return ICON_PATH

    size = 256
    img = np.zeros((size, size, 4), dtype=np.uint8)

    # Sfondo circolare/arrotondato blu notte scuro con bordo dorato
    center = (size // 2, size // 2)
    cv2.circle(img, center, 116, (34, 24, 16, 255), -1, lineType=cv2.LINE_AA)
    cv2.circle(img, center, 116, (142, 188, 211, 255), 6, lineType=cv2.LINE_AA)
    cv2.circle(img, center, 104, (52, 36, 24, 255), 2, lineType=cv2.LINE_AA)

    # Stella a 4 punte stile Primogemma / Genshin dorata al centro
    pts = []
    cx, cy = 128, 128
    outer_r = 78
    inner_r = 22
    for i in range(8):
        angle = i * (math.pi / 4.0) - (math.pi / 2.0)
        r = outer_r if i % 2 == 0 else inner_r
        px = int(round(cx + r * math.cos(angle)))
        py = int(round(cy + r * math.sin(angle)))
        pts.append([px, py])

    poly = np.array([pts], dtype=np.int32)
    cv2.fillPoly(img, poly, (150, 215, 245, 255), lineType=cv2.LINE_AA)
    cv2.polylines(img, poly, True, (210, 240, 255, 255), 3, lineType=cv2.LINE_AA)
    cv2.circle(img, center, 10, (255, 255, 255, 255), -1, lineType=cv2.LINE_AA)

    cv2.imwrite(ICON_PATH, img)
    return ICON_PATH


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def notify_existing_instance(port: int) -> bool:
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/app/window?action=show",
            method="POST",
        )
        urllib.request.urlopen(req, timeout=1.5)
        return True
    except Exception:
        return False


def wait_for_backend_ready(port: int, timeout_sec: float = 8.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if is_port_in_use(port):
            return True
        time.sleep(0.1)
    return False


def run_linux_gtk_desktop(port: int, hud_proc: Optional[subprocess.Popen]) -> None:
    """
    Finestra Desktop Nativa Linux (GTK 3.0 + WebKit2 4.1 + System Tray AppIndicator3).
    """
    # Imposta GTK_THEME scuro nell'ambiente PRIMA di avviare WebKitWebProcess,
    # così tutti i controlli nativi (<select>, scrollbar, popup) nel sottoprocesso WebKit sono scuri!
    os.environ["GTK_THEME"] = "Adwaita:dark"

    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, GLib, Gtk, WebKit2

    import backend
    from capture_adapter import interactive_select_roi_and_save

    GLib.set_prgname("genshintrack")
    GLib.set_application_name("GenshinTrack")

    # Forza il tema scuro GTK anche per i menu a tendina nativi di WebKit2
    try:
        gtk_settings = Gtk.Settings.get_default()
        if gtk_settings:
            gtk_settings.set_property("gtk-application-prefer-dark-theme", True)
    except Exception:
        pass

    win = Gtk.Window(title="GenshinTrack — Farming Tracker v7.2")
    win.set_default_size(1380, 860)
    win.set_position(Gtk.WindowPosition.CENTER)
    try:
        win.set_wmclass("genshintrack", "GenshinTrack")
    except Exception:
        pass

    icon_file = ensure_app_icon()
    if os.path.exists(icon_file):
        try:
            win.set_icon_from_file(icon_file)
        except Exception:
            pass

    webview = WebKit2.WebView()
    # Disabilita la cache su disco di WebKit così eventuali aggiornamenti CSS/JS sono sempre immediati
    try:
        ctx = webview.get_context()
        ctx.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        ctx.clear_cache()
    except Exception:
        pass

    # Imposta sfondo scuro immediato per evitare flash bianchi all'avvio
    bg_rgba = Gdk.RGBA()
    bg_rgba.parse("#0e121b")
    webview.set_background_color(bg_rgba)

    settings = webview.get_settings()
    settings.set_enable_developer_extras(False)
    settings.set_enable_write_console_messages_to_stdout(False)

    webview.load_uri(f"http://127.0.0.1:{port}/?t={int(time.time())}")
    win.add(webview)

    def perform_quit(*_args: Any) -> None:
        if hud_proc and hud_proc.poll() is None:
            hud_proc.send_signal(signal.SIGTERM)
        Gtk.main_quit()

    def handle_window_action(action: str) -> None:
        def _on_main() -> bool:
            if action == "show":
                win.deiconify()
                win.show_all()
                win.present()
            elif action == "hide":
                win.hide()
            elif action == "toggle":
                if win.get_visible():
                    win.hide()
                else:
                    win.show_all()
                    win.present()
            elif action == "quit":
                perform_quit()
            return False

        GLib.idle_add(_on_main)

    backend.window_action_callback = handle_window_action

    # Configura la System Tray (AppIndicator3 / AyatanaAppIndicator3)
    indicator = None
    for ind_mod in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(ind_mod, "0.1")
            mod = __import__(f"gi.repository.{ind_mod}", fromlist=[ind_mod])
            indicator = mod.Indicator.new(
                "genshintrack-tray",
                icon_file,
                mod.IndicatorCategory.APPLICATION_STATUS,
            )
            indicator.set_status(mod.IndicatorStatus.ACTIVE)
            indicator.set_title("GenshinTrack")

            menu = Gtk.Menu()

            item_toggle = Gtk.MenuItem(label="✦ Mostra / Nascondi GenshinTrack")
            item_toggle.connect("activate", lambda _: handle_window_action("toggle"))
            menu.append(item_toggle)

            item_roi = Gtk.MenuItem(label="🎯 Calibra Area Loot (ROI)")
            item_roi.connect(
                "activate",
                lambda _: threading.Thread(target=interactive_select_roi_and_save, daemon=True).start(),
            )
            menu.append(item_roi)

            menu.append(Gtk.SeparatorMenuItem())

            for mode_code, mode_lbl in (
                ("always", "👁 HUD: Sempre Visibile"),
                ("autohide", "👁 HUD: Auto-Hide (6s)"),
                ("hidden", "👁 HUD: Nascosto"),
            ):
                m_item = Gtk.MenuItem(label=mode_lbl)

                def _set_mode(_w: Any, m: str = mode_code) -> None:
                    cfg = backend.get_hud_config()
                    backend.save_hud_config(m, cfg.get("anchor", "top-center"), cfg.get("autohide_sec", 6))
                    backend.ws_manager.broadcast_from_thread(
                        backend.ws_manager.build_state_payload(msg_type="hud_config")
                    )

                m_item.connect("activate", _set_mode)
                menu.append(m_item)

            menu.append(Gtk.SeparatorMenuItem())

            item_quit = Gtk.MenuItem(label="✕ Esci da GenshinTrack")
            item_quit.connect("activate", perform_quit)
            menu.append(item_quit)

            menu.show_all()
            indicator.set_menu(menu)
            break
        except Exception:
            continue

    win.connect("destroy", perform_quit)
    win.show_all()
    Gtk.main()


def run_cross_platform_pywebview(port: int, hud_proc: Optional[subprocess.Popen]) -> None:
    """
    Finestra Desktop Nativa per Windows e macOS basata su `pywebview`.
    """
    import webview
    import backend

    win = webview.create_window(
        title="GenshinTrack — Farming Tracker v7.2",
        url=f"http://127.0.0.1:{port}/",
        width=1380,
        height=860,
        background_color="#0e121b",
    )

    def handle_window_action(action: str) -> None:
        if action == "show":
            win.show()
            win.restore()
        elif action == "hide":
            win.hide()
        elif action == "quit":
            win.destroy()

    backend.window_action_callback = handle_window_action
    try:
        webview.start()
    finally:
        if hud_proc and hud_proc.poll() is None:
            hud_proc.terminate()


def main() -> None:
    parser = argparse.ArgumentParser(description="GenshinTrack Native Desktop App")
    parser.add_argument("--port", type=int, default=8000, help="Porta locale del backend")
    parser.add_argument("--anchor", default="top-center", help="Posizione iniziale HUD")
    parser.add_argument("--no-capture", action="store_true", help="Avvia con cattura OCR disattivata")
    parser.add_argument("--minimized", action="store_true", help="Avvia direttamente ridotto in tray (Solo HUD)")
    parser.add_argument("--hud-only", action="store_true", help="Avvia solo il processo figlio dell'HUD Overlay")
    parser.add_argument("--select-roi", action="store_true", help="Avvia solo il selettore grafico ROI")
    args = parser.parse_args()

    # Su Windows/macOS imposta una cartella dati utente persistente (%APPDATA%\GenshinTrack)
    if not os.environ.get("GENSHINTRACK_DATA_DIR") and getattr(sys, "frozen", False):
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
            os.environ["GENSHINTRACK_DATA_DIR"] = os.path.join(appdata, "GenshinTrack")
        elif sys.platform == "darwin":
            os.environ["GENSHINTRACK_DATA_DIR"] = os.path.expanduser("~/Library/Application Support/GenshinTrack")
        else:
            os.environ["GENSHINTRACK_DATA_DIR"] = os.path.expanduser("~/.local/share/GenshinTrack")
        os.makedirs(os.environ["GENSHINTRACK_DATA_DIR"], exist_ok=True)

    # Supporto PyInstaller: se invocato come sottoprocesso '--hud-only' o '--select-roi', esegui ed esci
    if args.hud_only:
        from overlay_adapter import run_platform_overlay

        run_platform_overlay(ws_url=f"ws://127.0.0.1:{args.port}/ws/live", anchor=args.anchor)
        return

    if args.select_roi:
        import json
        from capture_adapter import _tkinter_rubberband_roi

        os.environ["GENSHINTRACK_TK_SUBPROC"] = "1"
        print("ROI_RESULT:" + json.dumps(_tkinter_rubberband_roi()))
        return

    ensure_app_icon()

    # Se GenshinTrack è già aperto in background, mostra la finestra esistente ed esci!
    if is_port_in_use(args.port):
        if notify_existing_instance(args.port):
            print("[GenshinTrack] Istanza già attiva: finestra portata in primo piano.")
            return

    os.environ["GENSHIN_CAPTURE"] = "0" if args.no_capture else "1"
    import backend

    # 1. Avvia il backend FastAPI + OCR in un daemon thread interno
    server_thread = threading.Thread(
        target=lambda: uvicorn.run(backend.app, host="127.0.0.1", port=args.port, log_level="warning"),
        daemon=True,
        name="FastAPI-Backend-Thread",
    )
    server_thread.start()
    wait_for_backend_ready(args.port)

    # 2. Avvia il processo dell'Overlay HUD In-Game (funziona sia da script Python sia da .exe PyInstaller)
    if getattr(sys, "frozen", False):
        hud_cmd = [sys.executable, "--hud-only", "--port", str(args.port), "--anchor", args.anchor]
    else:
        hud_cmd = [
            sys.executable,
            os.path.join(BASE_DIR, "overlay_adapter.py"),
        ]
    hud_proc: Optional[subprocess.Popen] = None
    try:
        hud_proc = subprocess.Popen(hud_cmd, cwd=BASE_DIR)

        # 3. Avvia la Finestra Desktop Nativa di sistema
        if sys.platform.startswith("linux"):
            try:
                run_linux_gtk_desktop(args.port, hud_proc)
            except Exception as e:
                print(f"[DESKTOP] GTK3/WebKit2 nativo non disponibile ({e}), fallback a finestra universale...")
                try:
                    run_cross_platform_pywebview(args.port, hud_proc)
                except Exception as e2:
                    print(f"[DESKTOP] pywebview non disponibile ({e2}), apertura nel browser predefinito...")
                    import webbrowser
                    webbrowser.open(f"http://127.0.0.1:{args.port}/")
                    try:
                        while True:
                            time.sleep(1)
                    except KeyboardInterrupt:
                        pass
        else:
            run_cross_platform_pywebview(args.port, hud_proc)
    except KeyboardInterrupt:
        pass
    finally:
        if hud_proc and hud_proc.poll() is None:
            hud_proc.terminate()
            try:
                hud_proc.wait(timeout=2.0)
            except Exception:
                hud_proc.kill()


if __name__ == "__main__":
    main()
