"""
Adattatore Cross-Platform per l'Overlay In-Game (HUD):
  - Linux Wayland (Hyprland / Sway / KDE Plasma): usa il motore nativo `GtkLayerShell` (`hud_overlay.py`).
  - Windows, macOS e Linux X11: usa `CrossPlatformHudWindow` (Tkinter Topmost + Click-Through Win32/macOS/X11).
"""
import asyncio
import json
import os
import sys
import threading
from typing import Any, Dict, List, Optional

import websockets


def is_gtk_layer_shell_available() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import GtkLayerShell  # noqa: F401

        return True
    except Exception:
        return False


class CrossPlatformHudWindow:
    """
    Overlay HUD In-Game per Windows, macOS e Linux X11.
    Supporta tutte le opzioni di personalizzazione:
      - Click-through nativo su Windows (WS_EX_LAYERED | WS_EX_TRANSPARENT via ctypes)
      - 8 Ancoraggi + Offset X / Y regolabile al pixel
      - Scala (60%..180%) e Opacità (0%..100%)
      - Orientamento Orizzontale / Verticale e Raggruppamento per Famiglia / Materiali Singoli
    """

    RARITY_COLORS = {
        1: "#e2e8f0",
        2: "#7cd992",
        3: "#66b2ff",
        4: "#d0a8ff",
        5: "#ffd46b",
    }

    def __init__(self, ws_url: str = "ws://127.0.0.1:8000/ws/live", anchor: str = "top-center") -> None:
        import tkinter as tk

        self.tk = tk
        self.ws_url = ws_url
        self.hud_cfg: Dict[str, Any] = {
            "mode": "always",
            "anchor": anchor,
            "autohide_sec": 6,
            "orientation": "horizontal",
            "grouping": "family",
            "max_per_row": 8,
            "scale": 100,
            "bg_opacity": 82,
            "offset_x": 0,
            "offset_y": 8,
            "show_names": False,
            "show_bars": True,
            "show_alchemy": True,
            "show_completed": False,
        }
        self.hud_mode = "always"
        self.autohide_sec = 6
        self._loot_mat_id: Optional[str] = None
        self._loot_amount: int = 0
        self._autohide_after_id: Optional[str] = None
        self._loot_after_id: Optional[str] = None
        self._img_cache: Dict[str, Any] = {}
        self._last_payload: Optional[Dict[str, Any]] = None

        self.root = tk.Tk()
        self.root.title("GenshinTrack HUD")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#0d111a")

        self._img_pil_cache: Dict[str, Any] = {}

        try:
            self.root.attributes("-alpha", 0.88)
        except Exception:
            pass

        self._apply_platform_click_through()

        self.container = tk.Frame(
            self.root,
            bg="#0d111a",
            highlightbackground="#d3bc8e",
            highlightthickness=1,
            padx=12,
            pady=6,
        )
        self.container.pack(fill=tk.BOTH, expand=True)

        self.ws_thread = threading.Thread(target=self._ws_worker, daemon=True)
        self.ws_thread.start()

    def _apply_platform_click_through(self) -> None:
        if sys.platform == "win32":
            try:
                import ctypes

                self.root.update_idletasks()
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
                gwl_exstyle = -20
                ws_ex_layered = 0x00080000
                ws_ex_transparent = 0x00000020
                style = ctypes.windll.user32.GetWindowLongW(hwnd, gwl_exstyle)
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, gwl_exstyle, style | ws_ex_layered | ws_ex_transparent
                )
            except Exception:
                pass

    def _reposition(self) -> None:
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()

        anchor = self.hud_cfg.get("anchor", "top-center")
        ox = max(0, int(self.hud_cfg.get("offset_x", 0)))
        oy = max(0, int(self.hud_cfg.get("offset_y", 8)))

        if anchor == "bottom-left":
            x, y = (ox if ox > 0 else 20), sh - h - (oy if oy > 0 else 68)
        elif anchor == "bottom-right":
            x, y = sw - w - (ox if ox > 0 else 24), sh - h - (oy if oy > 0 else 68)
        elif anchor == "bottom-center":
            x, y = max(0, (sw - w) // 2 + ox), sh - h - oy
        elif anchor == "top-left":
            x, y = (ox if ox > 0 else 280), oy
        elif anchor == "top-right":
            x, y = sw - w - (ox if ox > 0 else 24), oy
        elif anchor == "center-left":
            x, y = (ox if ox > 0 else 16), max(0, (sh - h) // 2 + oy)
        elif anchor == "center-right":
            x, y = sw - w - (ox if ox > 0 else 16), max(0, (sh - h) // 2 + oy)
        else:
            x, y = max(0, (sw - w) // 2 + ox), oy

        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _load_icon(self, icon_id: str, target_px: int = 36) -> Any:
        key = f"{icon_id}_{target_px}"
        if key in self._img_cache:
            return self._img_cache[key]
        base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(base_dir, "static", "icons", f"{icon_id}.png")
        if not os.path.exists(icon_path):
            data_dir = os.environ.get("GENSHINTRACK_DATA_DIR")
            if data_dir:
                alt = os.path.join(data_dir, "icons", f"{icon_id}.png")
                if os.path.exists(alt):
                    icon_path = alt
        if os.path.exists(icon_path):
            try:
                from PIL import Image, ImageTk

                pil_img = Image.open(icon_path).convert("RGBA")
                pil_img = pil_img.resize((target_px, target_px), Image.Resampling.LANCZOS)
                tk_img = ImageTk.PhotoImage(pil_img)
                self._img_cache[key] = tk_img
                return tk_img
            except Exception:
                try:
                    img = self.tk.PhotoImage(file=icon_path)
                    factor = max(1, img.width() // max(18, target_px))
                    img = img.subsample(factor, factor)
                    self._img_cache[key] = img
                    return img
                except Exception:
                    return None
        return None

    def _trigger_autohide_wakeup(self) -> None:
        if self.hud_mode == "hidden":
            self.root.withdraw()
            return
        self.root.deiconify()
        if self._autohide_after_id:
            self.root.after_cancel(self._autohide_after_id)
            self._autohide_after_id = None
        if self.hud_mode == "autohide":
            self._autohide_after_id = self.root.after(
                self.autohide_sec * 1000, lambda: self.root.withdraw()
            )

    def _render_state(self, payload: Dict[str, Any]) -> None:
        self._last_payload = payload
        hud_cfg = payload.get("hud_config") or {}
        self.hud_cfg.update(hud_cfg)
        new_mode = self.hud_cfg.get("mode", "always")
        self.autohide_sec = max(2, int(self.hud_cfg.get("autohide_sec", 6)))
        mode_changed = new_mode != self.hud_mode
        self.hud_mode = new_mode

        try:
            bg_op = max(15, min(100, int(self.hud_cfg.get("bg_opacity", 82))))
            self.root.attributes("-alpha", round(bg_op / 100.0, 2))
        except Exception:
            pass

        msg_type = payload.get("type", "update")
        if msg_type == "loot" and payload.get("loot_event"):
            ev = payload["loot_event"]
            self._loot_mat_id = ev.get("material_id")
            self._loot_amount = int(ev.get("amount", 1))
            if self._loot_after_id:
                self.root.after_cancel(self._loot_after_id)
            self._loot_after_id = self.root.after(4000, self._clear_loot)
            self._trigger_autohide_wakeup()
        elif self.hud_mode == "always":
            self.root.deiconify()
        elif self.hud_mode == "hidden":
            self.root.withdraw()
        elif self.hud_mode == "autohide" and (mode_changed or msg_type in ("init", "hud_config", "update")):
            self._trigger_autohide_wakeup()

        self._rebuild(payload)

    def _clear_loot(self) -> None:
        self._loot_mat_id = None
        self._loot_amount = 0
        if self._last_payload:
            self._rebuild(self._last_payload)

    def _rebuild(self, payload: Dict[str, Any]) -> None:
        for child in self.container.winfo_children():
            child.destroy()

        tk = self.tk
        scale = max(60, min(180, int(self.hud_cfg.get("scale", 100)))) / 100.0
        font_sz = max(8, int(round(11 * scale)))
        icon_px = max(20, int(round(36 * scale)))
        orientation = self.hud_cfg.get("orientation", "horizontal")
        grouping = self.hud_cfg.get("grouping", "family")
        max_per_row = 1 if orientation == "vertical" else max(1, int(self.hud_cfg.get("max_per_row", 8)))
        show_names = bool(self.hud_cfg.get("show_names", False))
        show_alchemy = bool(self.hud_cfg.get("show_alchemy", True))

        fams: List[Dict[str, Any]] = payload.get("hud_families", [])
        if not fams:
            lbl = tk.Label(
                self.container,
                text="✓ Obiettivi completati!",
                fg="#7cd992",
                bg="#0d111a",
                font=("Sans", font_sz, "bold"),
            )
            lbl.pack()
            self._reposition()
            return

        items_to_draw: List[Dict[str, Any]] = []
        if grouping == "individual":
            for fam in fams:
                for t in fam.get("tiers", []):
                    items_to_draw.append(
                        {
                            "icon_id": t.get("material_id") or fam.get("icon_id"),
                            "name": t.get("name_it") or t.get("name_en") or "",
                            "tiers": [t],
                            "all_tids": [t.get("material_id")],
                            "craft_ready": False,
                        }
                    )
        else:
            for fam in fams:
                items_to_draw.append(
                    {
                        "icon_id": fam.get("icon_id") or fam.get("rep_id"),
                        "name": fam.get("name_it") or fam.get("name_en") or "",
                        "tiers": fam.get("tiers", []),
                        "all_tids": fam.get("all_tier_ids", []),
                        "craft_ready": bool(fam.get("craft_completes_family")),
                    }
                )

        for r_start in range(0, len(items_to_draw), max_per_row):
            row_slice = items_to_draw[r_start : r_start + max_per_row]
            row_frame = tk.Frame(self.container, bg="#0d111a")
            row_frame.pack(anchor="w" if orientation == "vertical" else "center", pady=2)

            for item in row_slice:
                tiers = item["tiers"]
                is_hit = self._loot_mat_id in item["all_tids"]
                border_col = "#ffd76e" if is_hit else ("#66f2c2" if item["craft_ready"] and show_alchemy else "#2d3748")

                pill = tk.Frame(
                    row_frame,
                    bg="#181e2e",
                    highlightbackground=border_col,
                    highlightthickness=1,
                    padx=int(round(8 * scale)),
                    pady=int(round(4 * scale)),
                )
                pill.pack(side=tk.LEFT, padx=4)

                img = self._load_icon(item["icon_id"], target_px=icon_px)
                if img:
                    ilbl = tk.Label(pill, image=img, bg="#181e2e")
                    ilbl.pack(side=tk.LEFT, padx=(0, 6))

                if show_names and item["name"]:
                    nm = item["name"][:18]
                    nlbl = tk.Label(pill, text=nm, fg="#cbd5e1", bg="#181e2e", font=("Sans", max(8, font_sz - 1)))
                    nlbl.pack(side=tk.LEFT, padx=(0, 6))

                for t in tiers:
                    cur_q = int(t.get("current_qty", 0))
                    tgt_q = max(1, int(t.get("target_qty", 1)))
                    c_add = int(t.get("craftable_add", 0)) if show_alchemy else 0
                    r = max(1, min(5, int(t.get("rarity", 1))))
                    col = self.RARITY_COLORS.get(r, "#e2e8f0")
                    txt = f"{cur_q}/{tgt_q}" + (f" ⚗+{c_add}" if c_add > 0 else "")
                    tlbl = tk.Label(pill, text=txt, fg=col, bg="#181e2e", font=("Sans", font_sz, "bold"))
                    tlbl.pack(side=tk.LEFT, padx=4)

        self._reposition()

    def _ws_worker(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(self._ws_listen())

    async def _ws_listen(self) -> None:
        while True:
            try:
                async with websockets.connect(self.ws_url) as ws:
                    async for message in ws:
                        data = json.loads(message)
                        self.root.after(0, self._render_state, data)
            except Exception:
                await asyncio.sleep(2.0)

    def run(self) -> None:
        self.root.mainloop()


def run_platform_overlay(ws_url: str = "ws://127.0.0.1:8000/ws/live", anchor: str = "top-center") -> None:
    """Avvia l'overlay nativo più adatto per l'OS corrente."""
    if is_gtk_layer_shell_available():
        from gi.repository import Gtk
        from hud_overlay import GenshinHudWindow

        win = GenshinHudWindow(ws_url=ws_url, anchor=anchor)
        win.connect("destroy", Gtk.main_quit)
        win.show_all()
        Gtk.main()
    else:
        hud = CrossPlatformHudWindow(ws_url=ws_url, anchor=anchor)
        hud.run()


if __name__ == "__main__":
    run_platform_overlay()
