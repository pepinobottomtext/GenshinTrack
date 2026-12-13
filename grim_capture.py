import json
import subprocess
from typing import Dict, Optional, Tuple
import cv2
import numpy as np


# Coordinate di riferimento standard per la lista di drop RACCOLTI (lato sinistro sotto la minimappa) a 1920x1080.
# Nota: a destra del personaggio (x~1180) compare invece il prompt di interazione [F] PRIMA della raccolta!
BASE_1080P_ROI = {
    "x": 35,
    "y": 430,
    "width": 420,
    "height": 300,
}


def get_hyprland_monitors() -> list:
    """Restituisce la lista dei monitor attivi su Hyprland tramite hyprctl."""
    try:
        res = subprocess.run(
            ["hyprctl", "monitors", "-j"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
            check=True,
        )
        return json.loads(res.stdout.decode("utf-8"))
    except Exception:
        return []


def is_genshin_track_active_window() -> bool:
    """Restituisce True se la finestra attualmente in primo piano su Hyprland è GenshinTrack stesso."""
    try:
        res = subprocess.run(
            ["hyprctl", "activewindow", "-j"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=0.5,
            check=True,
        )
        aw = json.loads(res.stdout.decode("utf-8"))
        cls = (aw.get("class") or "").strip().lower()
        title = (aw.get("title") or "").strip().lower()
        if "genshintrack" in cls or "genshintrack" in title:
            return True
    except Exception:
        pass
    return False


def get_genshin_window() -> Optional[Dict]:
    """Cerca la finestra reale del gioco Genshin Impact tra i client di Hyprland (escludendo browser e tracker)."""
    try:
        res = subprocess.run(
            ["hyprctl", "clients", "-j"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
            check=True,
        )
        clients = json.loads(res.stdout.decode("utf-8"))
        for c in clients:
            cls = (c.get("class") or "").strip().lower()
            title = (c.get("title") or "").strip().lower()
            if "genshintrack" in cls or "genshintrack" in title or "firefox" in cls or "chrome" in cls or "brave" in cls:
                continue
            if "genshinimpact" in cls or title == "genshin impact":
                at = c.get("at", [0, 0])
                size = c.get("size", [1920, 1080])
                if int(size[0]) >= 1280 and int(size[1]) >= 720:
                    return {
                        "x": int(at[0]),
                        "y": int(at[1]),
                        "width": int(size[0]),
                        "height": int(size[1]),
                        "title": c.get("title"),
                        "address": c.get("address"),
                        "class": c.get("class"),
                    }
    except Exception:
        pass
    return None


def resolve_target_surface(monitor_name: Optional[str] = "DP-3", prefer_game_window: bool = True) -> Dict[str, int]:
    """
    Determina l'area di gioco (offset x, y globali e risoluzione width, height).
    1. Se Genshin Impact è aperto, usa la geometria della finestra del gioco.
    2. Altrimenti cerca il monitor specificato (default: DP-3) tramite hyprctl.
    """
    if prefer_game_window:
        win = get_genshin_window()
        if win and win["width"] >= 1280 and win["height"] >= 720:
            return win

    monitors = get_hyprland_monitors()
    if monitors:
        if monitor_name:
            for m in monitors:
                if m.get("name") == monitor_name:
                    scale = float(m.get("scale") or 1.0)
                    return {
                        "x": int(m["x"]),
                        "y": int(m["y"]),
                        "width": int(round(m["width"] / scale)),
                        "height": int(round(m["height"] / scale)),
                    }
        # Fallback: monitor con x=2880 (tipico DP-3) o con refreshRate maggiore
        best = max(monitors, key=lambda m: (m.get("name") == "DP-3", float(m.get("refreshRate", 0))))
        scale = float(best.get("scale") or 1.0)
        return {
            "x": int(best["x"]),
            "y": int(best["y"]),
            "width": int(round(best["width"] / scale)),
            "height": int(round(best["height"] / scale)),
        }

    # Fallback se hyprctl non risponde ma sappiamo che DP-3 è a 2880,0 2560x1440
    if monitor_name == "DP-3":
        return {"x": 2880, "y": 0, "width": 2560, "height": 1440}
    return {"x": 0, "y": 0, "width": 1920, "height": 1080}


def compute_scaled_roi(
    surface: Dict[str, int],
    base_roi: Dict[str, int] = BASE_1080P_ROI,
) -> Dict[str, int]:
    """
    Scala automaticamente le coordinate ROI da 1920x1080 alla risoluzione reale
    della superficie di gioco e applica l'offset multi-monitor di Hyprland.
    """
    scale_x = surface["width"] / 1920.0
    scale_y = surface["height"] / 1080.0

    rel_x = int(round(base_roi["x"] * scale_x))
    rel_y = int(round(base_roi["y"] * scale_y))
    width = int(round(base_roi["width"] * scale_x))
    height = int(round(base_roi["height"] * scale_y))

    return {
        "x": surface["x"] + rel_x,
        "y": surface["y"] + rel_y,
        "rel_x": rel_x,
        "rel_y": rel_y,
        "width": width,
        "height": height,
        "surface_x": surface["x"],
        "surface_y": surface["y"],
        "surface_width": surface["width"],
        "surface_height": surface["height"],
    }


class GrimRoiCapture:
    """
    Cattura ultra-veloce di una Region of Interest (ROI) su Wayland/Hyprland tramite grim.
    Gestisce automaticamente l'offset multi-monitor e la scalatura della risoluzione.
    """

    def __init__(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        monitor: Optional[str] = "DP-3",
        relative_to_monitor: bool = False,
    ):
        self.monitor = monitor
        self.surface = resolve_target_surface(monitor_name=monitor)

        if x is None or y is None or width is None or height is None:
            scaled = compute_scaled_roi(self.surface)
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
            self.width = int(width)
            self.height = int(height)

        self._update_cmd()

    def _update_cmd(self) -> None:
        self.geometry = f"{self.x},{self.y} {self.width}x{self.height}"
        self.cmd = ["grim", "-g", self.geometry, "-t", "ppm", "-"]

    def set_roi(self, x: int, y: int, width: int, height: int, relative_to_monitor: bool = False) -> None:
        """Aggiorna dinamicamente le coordinate della ROI."""
        if relative_to_monitor:
            self.x = self.surface["x"] + int(x)
            self.y = self.surface["y"] + int(y)
        else:
            self.x = int(x)
            self.y = int(y)
        self.width = max(16, int(width))
        self.height = max(16, int(height))
        self._update_cmd()

    @classmethod
    def from_slurp(cls) -> "GrimRoiCapture":
        """Permette di selezionare interattivamente la ROI a schermo con il mouse tramite slurp."""
        res = subprocess.run(
            ["slurp", "-f", "%x %y %w %h"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        parts = [int(p) for p in res.stdout.decode("utf-8").strip().split()]
        return cls(x=parts[0], y=parts[1], width=parts[2], height=parts[3], relative_to_monitor=False)

    def capture_roi(self) -> Optional[np.ndarray]:
        """
        Cattura la ROI ed emette direttamente un'immagine BGR compatibile con OpenCV
        in circa 2-4 ms senza scritture su disco.
        """
        try:
            result = subprocess.run(
                self.cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
            )
        except (subprocess.TimeoutExpired, OSError):
            return None

        if result.returncode != 0 or not result.stdout:
            return None

        img_array = np.frombuffer(result.stdout, dtype=np.uint8)
        frame = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        return frame
