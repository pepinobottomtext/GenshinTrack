"""
Adattatore Cross-Platform per la Cattura Schermo (ROI) e Calibrazione Interattiva:
  - Linux Wayland wlroots (Hyprland / Sway): usa `grim` (in RAM) e `slurp`.
  - Linux KDE Plasma Wayland (KWin): usa `spectacle` su RAM disk (`/dev/shm`) e selettore grafico GTK/Cairo.
  - Linux X11 (KDE X11 / GNOME / XFCE), Windows e macOS: usa `mss` (XShm / DirectX / CoreGraphics).
"""
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

from calibrate_roi import CONFIG_PATH, load_saved_roi
from grim_capture import BASE_1080P_ROI, GrimRoiCapture, compute_scaled_roi

_GRIM_WORKING_CACHE: Optional[bool] = None


def is_wayland_grim_working() -> bool:
    """
    Verifica se `grim` è installato E supportato dal compositor Wayland corrente
    (True su Hyprland/Sway, False su KDE Plasma KWin o GNOME).
    """
    global _GRIM_WORKING_CACHE
    if _GRIM_WORKING_CACHE is not None:
        return _GRIM_WORKING_CACHE

    if not (
        sys.platform.startswith("linux")
        and bool(os.environ.get("WAYLAND_DISPLAY"))
        and shutil.which("grim") is not None
    ):
        _GRIM_WORKING_CACHE = False
        return False

    try:
        res = subprocess.run(
            ["grim", "-g", "0,0 1x1", "-t", "ppm", "-"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        )
        _GRIM_WORKING_CACHE = res.returncode == 0
    except Exception:
        _GRIM_WORKING_CACHE = False
    return _GRIM_WORKING_CACHE


def is_kde_wayland_spectacle_available() -> bool:
    return (
        sys.platform.startswith("linux")
        and bool(os.environ.get("WAYLAND_DISPLAY"))
        and not is_wayland_grim_working()
        and shutil.which("spectacle") is not None
    )


def get_primary_screen_geometry() -> Dict[str, int]:
    """Rileva la risoluzione del monitor principale tramite Gdk (Linux) o mss (Win/Mac)."""
    if sys.platform.startswith("linux"):
        try:
            import gi

            gi.require_version("Gdk", "3.0")
            from gi.repository import Gdk

            display = Gdk.Display.get_default()
            if display and display.get_n_monitors() > 0:
                mon = display.get_primary_monitor() or display.get_monitor(0)
                if mon:
                    geom = mon.get_geometry()
                    return {
                        "x": int(geom.x),
                        "y": int(geom.y),
                        "width": int(geom.width),
                        "height": int(geom.height),
                    }
        except Exception:
            pass

    try:
        import mss

        with mss.mss() as sct:
            m = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            return {
                "x": int(m["left"]),
                "y": int(m["top"]),
                "width": int(m["width"]),
                "height": int(m["height"]),
            }
    except Exception:
        return {"x": 0, "y": 0, "width": 1920, "height": 1080}


class KdeSpectacleRoiCapture:
    """
    Motore di cattura ROI per KDE Plasma Wayland (KWin) tramite `spectacle` su RAM disk `/dev/shm`.
    """

    def __init__(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        relative_to_monitor: bool = False,
    ) -> None:
        self.surface = get_primary_screen_geometry()
        if x is None or y is None or width is None or height is None:
            scaled = compute_scaled_roi(self.surface, BASE_1080P_ROI)
            self.x = scaled["x"]
            self.y = scaled["y"]
            self.width = scaled["width"]
            self.height = scaled["height"]
        else:
            self.x = int(x)
            self.y = int(y)
            self.width = max(16, int(width))
            self.height = max(16, int(height))

        self.shm_path = f"/dev/shm/genshintrack_kde_{os.getpid()}.ppm"
        self.geometry = f"{self.x},{self.y} {self.width}x{self.height} (kde-spectacle)"

    def capture_roi(self) -> Optional[np.ndarray]:
        try:
            res = subprocess.run(
                ["spectacle", "-b", "-n", "-a", "-o", self.shm_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            )
            if res.returncode != 0 or not os.path.exists(self.shm_path):
                return None
            img = cv2.imread(self.shm_path, cv2.IMREAD_COLOR)
            if img is None:
                return None
            h_img, w_img = img.shape[:2]
            # Ritaglia la ROI (supportando sia coordinate globali sia relative alla finestra attiva)
            rx = self.x if self.x + self.width <= w_img else (self.x % max(1, w_img))
            ry = self.y if self.y + self.height <= h_img else (self.y % max(1, h_img))
            x1 = max(0, min(w_img - 16, rx))
            y1 = max(0, min(h_img - 16, ry))
            x2 = min(w_img, x1 + self.width)
            y2 = min(h_img, y1 + self.height)
            return img[y1:y2, x1:x2]
        except Exception:
            return None


class MssRoiCapture:
    """
    Motore di cattura ROI Cross-Platform basato su `mss` (Windows, macOS, Linux KDE X11 / Xorg).
    """

    def __init__(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        monitor: Optional[str] = None,
        relative_to_monitor: bool = False,
    ) -> None:
        import mss

        self._sct = mss.mss()
        monitors = self._sct.monitors
        total_desktop = monitors[0]
        mon_geom = monitors[1] if len(monitors) > 1 else total_desktop
        self.surface = {
            "x": int(mon_geom["left"]),
            "y": int(mon_geom["top"]),
            "width": int(mon_geom["width"]),
            "height": int(mon_geom["height"]),
        }

        # Se le coordinate salvate provengono da un altro PC multi-monitor e cadono fuori dallo schermo, ricalcola
        if (
            x is None
            or y is None
            or width is None
            or height is None
            or int(x) >= int(total_desktop["left"]) + int(total_desktop["width"])
            or int(y) >= int(total_desktop["top"]) + int(total_desktop["height"])
        ):
            scaled = compute_scaled_roi(self.surface, BASE_1080P_ROI)
            self.x = scaled["x"]
            self.y = scaled["y"]
            self.width = scaled["width"]
            self.height = scaled["height"]
        else:
            if relative_to_monitor:
                self.x = self.surface["x"] + int(x)
                self.y = self.surface["y"] + int(y)
            else:
                self.x = int(x)
                self.y = int(y)
            self.width = max(16, int(width))
            self.height = max(16, int(height))

        self.geometry = f"{self.x},{self.y} {self.width}x{self.height} (mss)"

    def capture_roi(self) -> Optional[np.ndarray]:
        try:
            bbox = {
                "left": self.x,
                "top": self.y,
                "width": self.width,
                "height": self.height,
            }
            sct_img = self._sct.grab(bbox)
            arr = np.asarray(sct_img, dtype=np.uint8)
            return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
        except Exception:
            return None


def create_platform_capture(
    x: Optional[int] = None,
    y: Optional[int] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    monitor: Optional[str] = "DP-3",
    relative_to_monitor: bool = False,
) -> Any:
    """
    Restituisce l'istanza di cattura ottimale per il sistema operativo e compositor corrente:
      1. GrimRoiCapture su Linux Wayland wlroots (Hyprland / Sway)
      2. KdeSpectacleRoiCapture su Linux KDE Plasma Wayland (KWin)
      3. MssRoiCapture su Linux X11 (KDE X11), Windows e macOS
    """
    if is_wayland_grim_working():
        return GrimRoiCapture(
            x=x,
            y=y,
            width=width,
            height=height,
            monitor=monitor,
            relative_to_monitor=relative_to_monitor,
        )
    if is_kde_wayland_spectacle_available():
        return KdeSpectacleRoiCapture(
            x=x,
            y=y,
            width=width,
            height=height,
            relative_to_monitor=relative_to_monitor,
        )
    return MssRoiCapture(
        x=x,
        y=y,
        width=width,
        height=height,
        monitor=monitor,
        relative_to_monitor=relative_to_monitor,
    )


def interactive_select_roi_and_save() -> Optional[Dict[str, Any]]:
    """
    Avvia la selezione interattiva dell'area Loot (ROI) con il mouse:
      - Su Hyprland/Sway usa `slurp`.
      - Su KDE Plasma / Linux usa il selettore grafico nativo GTK3 + Cairo.
      - Su Windows / macOS usa il selettore grafico Tkinter.
    """
    coords: Optional[Tuple[int, int, int, int]] = None

    if is_wayland_grim_working() and shutil.which("slurp"):
        try:
            cap = GrimRoiCapture.from_slurp()
            coords = (cap.x, cap.y, cap.width, cap.height)
        except Exception:
            coords = None
    elif sys.platform.startswith("linux"):
        coords = _gtk_rubberband_roi()
        if not coords:
            coords = _tkinter_rubberband_roi()
    else:
        coords = _tkinter_rubberband_roi()

    if not coords:
        return None

    x, y, w, h = coords
    saved = load_saved_roi()
    saved.update(
        {
            "x": int(x),
            "y": int(y),
            "width": max(32, int(w)),
            "height": max(32, int(h)),
            "threshold": int(saved.get("threshold", 210)),
        }
    )
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2)
    return saved


def _gtk_rubberband_roi() -> Optional[Tuple[int, int, int, int]]:
    """
    Selettore rettangolare a tutto schermo basato su GTK3 + Cairo (funziona su KDE Plasma Wayland/X11, GNOME, ecc.).
    Eseguito in un sottoprocesso isolato per non interferire col loop GTK principale.
    """
    code = r"""
import sys, json, gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk
import cairo

res = {"box": None}
win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
win.set_decorated(False)
win.set_app_paintable(True)
win.set_keep_above(True)
win.fullscreen()

screen = win.get_screen()
visual = screen.get_rgba_visual()
if visual and screen.is_composited():
    win.set_visual(visual)

win.add_events(
    Gdk.EventMask.BUTTON_PRESS_MASK
    | Gdk.EventMask.BUTTON_RELEASE_MASK
    | Gdk.EventMask.POINTER_MOTION_MASK
    | Gdk.EventMask.KEY_PRESS_MASK
)

state = {"dragging": False, "sx": 0, "sy": 0, "cx": 0, "cy": 0, "rx": 0, "ry": 0}

def on_draw(widget, cr):
    cr.set_source_rgba(0.04, 0.06, 0.10, 0.45)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)

    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(20)
    cr.set_source_rgb(1.0, 0.83, 0.42)
    cr.move_to(120, 60)
    cr.show_text("Trascina col mouse il rettangolo sull'area dei drop di Genshin Impact (ESC per annullare)")

    if state["dragging"]:
        x = min(state["sx"], state["cx"])
        y = min(state["sy"], state["cy"])
        w = abs(state["cx"] - state["sx"])
        h = abs(state["cy"] - state["sy"])
        cr.set_source_rgba(1.0, 0.83, 0.42, 0.18)
        cr.rectangle(x, y, w, h)
        cr.fill()
        cr.set_source_rgba(1.0, 0.83, 0.42, 0.95)
        cr.set_line_width(2.5)
        cr.rectangle(x, y, w, h)
        cr.stroke()
    return False

def on_press(w, ev):
    state["dragging"] = True
    state["sx"] = int(ev.x)
    state["sy"] = int(ev.y)
    state["cx"] = int(ev.x)
    state["cy"] = int(ev.y)
    state["rx"] = int(ev.x_root - ev.x)
    state["ry"] = int(ev.y_root - ev.y)
    w.queue_draw()

def on_motion(w, ev):
    if state["dragging"]:
        state["cx"] = int(ev.x)
        state["cy"] = int(ev.y)
        w.queue_draw()

def on_release(w, ev):
    if state["dragging"]:
        x1, x2 = sorted([state["sx"], int(ev.x)])
        y1, y2 = sorted([state["sy"], int(ev.y)])
        if (x2 - x1) >= 24 and (y2 - y1) >= 20:
            res["box"] = [state["rx"] + x1, state["ry"] + y1, x2 - x1, y2 - y1]
    Gtk.main_quit()

def on_key(w, ev):
    if ev.keyval == Gdk.KEY_Escape:
        Gtk.main_quit()

win.connect("draw", on_draw)
win.connect("button-press-event", on_press)
win.connect("motion-notify-event", on_motion)
win.connect("button-release-event", on_release)
win.connect("key-press-event", on_key)
win.show_all()
Gtk.main()
print("ROI_RESULT:" + json.dumps(res["box"]))
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60.0,
            text=True,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("ROI_RESULT:"):
                data = json.loads(line.split("ROI_RESULT:", 1)[1])
                if data and len(data) == 4:
                    return (int(data[0]), int(data[1]), int(data[2]), int(data[3]))
    except Exception:
        pass
    return None


def _tkinter_rubberband_roi() -> Optional[Tuple[int, int, int, int]]:
    """Selettore rettangolare a tutto schermo per Windows e macOS (eseguito in sottoprocesso isolato)."""
    if os.environ.get("GENSHINTRACK_TK_SUBPROC") != "1":
        try:
            env = os.environ.copy()
            env["GENSHINTRACK_TK_SUBPROC"] = "1"
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, "--select-roi"]
            else:
                code = "import json; from capture_adapter import _tkinter_rubberband_roi; print('ROI_RESULT:' + json.dumps(_tkinter_rubberband_roi()))"
                cmd = [sys.executable, "-c", code]
            proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60.0, text=True)
            for line in proc.stdout.splitlines():
                if line.startswith("ROI_RESULT:"):
                    data = json.loads(line.split("ROI_RESULT:", 1)[1])
                    if data and len(data) == 4:
                        return (int(data[0]), int(data[1]), int(data[2]), int(data[3]))
            return None
        except Exception:
            pass
    try:
        import tkinter as tk

        result: Dict[str, Optional[Tuple[int, int, int, int]]] = {"box": None}
        root = tk.Tk()
        root.attributes("-alpha", 0.32)
        root.attributes("-topmost", True)
        root.overrideredirect(True)
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f"{sw}x{sh}+0+0")
        root.configure(bg="#0b0f19", cursor="crosshair")

        canvas = tk.Canvas(root, bg="#0b0f19", highlightthickness=0)
        canvas.pack(fill=tk.BOTH, expand=True)
        canvas.create_text(
            sw // 2,
            60,
            text="Trascina col mouse il rettangolo sull'area dei drop di Genshin Impact (ESC per annullare)",
            fill="#ffd46b",
            font=("Sans", 16, "bold"),
        )

        state = {"sx": 0, "sy": 0, "rect": None}

        def on_press(ev: Any) -> None:
            state["sx"] = ev.x_root
            state["sy"] = ev.y_root
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(
                ev.x, ev.y, ev.x, ev.y, outline="#ffd46b", width=3
            )

        def on_drag(ev: Any) -> None:
            if state["rect"]:
                canvas.coords(
                    state["rect"],
                    state["sx"] - root.winfo_rootx(),
                    state["sy"] - root.winfo_rooty(),
                    ev.x,
                    ev.y,
                )

        def on_release(ev: Any) -> None:
            x1, x2 = sorted([state["sx"], ev.x_root])
            y1, y2 = sorted([state["sy"], ev.y_root])
            if (x2 - x1) >= 24 and (y2 - y1) >= 20:
                result["box"] = (x1, y1, x2 - x1, y2 - y1)
            root.destroy()

        root.bind("<Escape>", lambda e: root.destroy())
        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        root.mainloop()
        return result["box"]
    except Exception:
        return None
