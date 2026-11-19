"""
In-Game HUD Overlay per Wayland / Hyprland / KDE Plasma basato su gtk-layer-shell (wlr-layer-shell).

Caratteristiche v7.2 (Completamente Personalizzabile dall'Utente):
  - Posizione libera: 8 punti di ancoraggio + Offset X / Y regolabile al pixel
  - Dimensioni e Scala: dal 60% (Mini) al 180% (XL) con ridimensionamento dinamico di icone, font e barre
  - Opacità Sfondo: da 0% (Solo icone fluttuanti) a 100% (Solido)
  - Struttura a scelta:
      * Orientamento: Barra Orizzontale (con N elementi per riga) oppure Colonna Verticale
      * Raggruppamento: Per Famiglia (1 icona con rarità 1★-5★) oppure Materiali Singoli Separati
      * Elementi opzionali: Nomi Materiali ON/OFF, Barre Progresso ON/OFF, Bonus Alchimia 3->1 ON/OFF
  - Layer OVERLAY completamente trasparente e Click-Through al 100% (input region vuota tramite Cairo)
"""
import argparse
import asyncio
import json
import os
import threading
from typing import Any, Dict, List, Optional

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell  # noqa: E402
import websockets  # noqa: E402


def build_dynamic_hud_css(scale: int = 100, bg_opacity: int = 82) -> bytes:
    s = max(0.6, min(1.8, scale / 100.0))
    alpha = max(0.0, min(1.0, bg_opacity / 100.0))
    pill_alpha = min(1.0, alpha + 0.08) if alpha > 0.02 else 0.0
    border_alpha = min(1.0, alpha * 0.68) if alpha > 0.05 else 0.0
    pill_border_alpha = 0.16 if alpha > 0.05 else 0.0

    font_main = max(9, int(round(14 * s)))
    font_name = max(8, int(round(11 * s)))
    font_craft = max(8, int(round(12 * s)))
    pad_strip_v = max(3, int(round(8 * s)))
    pad_strip_h = max(6, int(round(14 * s)))
    pad_pill_v = max(3, int(round(7 * s)))
    pad_pill_h = max(6, int(round(12 * s)))
    pbar_w = max(32, int(round(56 * s)))
    pbar_h = max(3, int(round(6 * s)))

    css = f"""
window {{
    background-color: transparent;
}}

.hud-strip {{
    background-color: rgba(13, 17, 26, {alpha:.2f});
    border: 1px solid rgba(211, 188, 142, {border_alpha:.2f});
    border-radius: 16px;
    padding: {pad_strip_v}px {pad_strip_h}px;
}}

.status-dot-ok {{
    color: #7cd992;
    font-size: {font_main}px;
    font-weight: bold;
    padding-right: 4px;
}}

.status-dot-warn {{
    color: #f4c96b;
    font-size: {font_main}px;
    font-weight: bold;
    padding-right: 4px;
}}

.family-pill {{
    background-color: rgba(24, 30, 46, {pill_alpha:.2f});
    border: 1px solid rgba(255, 255, 255, {pill_border_alpha:.2f});
    border-radius: 12px;
    padding: {pad_pill_v}px {pad_pill_h}px;
}}

.family-pill-loot {{
    background-color: rgba(58, 49, 28, 0.94);
    border: 1px solid rgba(255, 215, 110, 0.98);
    border-radius: 12px;
    padding: {pad_pill_v}px {pad_pill_h}px;
}}

.family-pill-craft-ready {{
    background-color: rgba(20, 44, 42, 0.92);
    border: 1px solid rgba(102, 242, 194, 0.85);
    border-radius: 12px;
    padding: {pad_pill_v}px {pad_pill_h}px;
}}

.mat-name-lbl {{
    color: #cbd5e1;
    font-weight: bold;
    font-size: {font_name}px;
}}

.craft-bonus-badge {{
    color: #66f2c2;
    font-weight: bold;
    font-size: {font_craft}px;
}}

.tier-count-r1 {{
    color: #e2e8f0;
    font-weight: bold;
    font-size: {font_main}px;
}}

.tier-count-r2 {{
    color: #7cd992;
    font-weight: bold;
    font-size: {font_main}px;
}}

.tier-count-r3 {{
    color: #66b2ff;
    font-weight: bold;
    font-size: {font_main}px;
}}

.tier-count-r4 {{
    color: #d0a8ff;
    font-weight: bold;
    font-size: {font_main}px;
}}

.tier-count-r5 {{
    color: #ffd46b;
    font-weight: bold;
    font-size: {font_main}px;
}}

.loot-delta-badge {{
    color: #ffe57f;
    font-weight: bold;
    font-size: {font_main}px;
}}

.hud-empty-lbl {{
    color: #d3bc8e;
    font-weight: bold;
    font-size: {font_main}px;
    padding: 4px 10px;
}}

progressbar trough {{
    background-color: rgba(255, 255, 255, 0.16);
    border-radius: 4px;
    min-height: {pbar_h}px;
    min-width: {pbar_w}px;
}}

progressbar progress {{
    background-color: #d3bc8e;
    border-radius: 4px;
    min-height: {pbar_h}px;
}}

progressbar.pbar-r2 progress {{
    background-color: #7cd992;
}}

progressbar.pbar-r3 progress {{
    background-color: #66b2ff;
}}

progressbar.pbar-r4 progress {{
    background-color: #d0a8ff;
}}

progressbar.pbar-r5 progress {{
    background-color: #ffd46b;
}}
"""
    return css.encode("utf-8")


def find_gdk_monitor(target_x: int = 2880, roi_x: Optional[int] = None, roi_y: Optional[int] = None) -> Optional[Gdk.Monitor]:
    """
    Individua il Gdk.Monitor corrispondente al monitor di gioco:
    1. Se è presente una ROI calibrata (roi_x, roi_y o da roi_config.json), seleziona il monitor che la contiene.
    2. Altrimenti cerca il monitor a target_x (es. DP-3 a x=2880) o quello con refresh rate più alto.
    """
    display = Gdk.Display.get_default()
    if not display:
        return None
    if roi_x is None or roi_y is None:
        data_dir = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
        cfg_path = os.path.join(data_dir, "roi_config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "x" in data and "y" in data:
                    roi_x = int(data["x"])
                    roi_y = int(data["y"])
            except Exception:
                pass

    n = display.get_n_monitors()
    if roi_x is not None and roi_y is not None:
        for i in range(n):
            mon = display.get_monitor(i)
            geom = mon.get_geometry()
            if geom.x <= roi_x < geom.x + geom.width and geom.y <= roi_y < geom.y + geom.height:
                return mon

    best_mon = None
    best_rate = -1
    for i in range(n):
        mon = display.get_monitor(i)
        geom = mon.get_geometry()
        if geom.x == target_x:
            return mon
        rate = mon.get_refresh_rate()
        if rate > best_rate:
            best_rate = rate
            best_mon = mon
    return best_mon


class GenshinHudWindow(Gtk.Window):
    def __init__(
        self,
        ws_url: str = "ws://127.0.0.1:8000/ws/live",
        anchor: str = "top-center",
        lang: str = "bilingual",
    ) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.ws_url = ws_url
        self.lang = lang
        self.current_anchor_key = ""
        self.hud_mode = "always"  # 'always' | 'autohide' | 'hidden'
        self.autohide_sec = 6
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
        self._css_provider = Gtk.CssProvider()
        self._current_style_key = ""

        self._loot_highlight_mat_id: Optional[str] = None
        self._loot_highlight_amount: int = 0
        self._loot_timer_id: Optional[int] = None
        self._autohide_timer_id: Optional[int] = None
        self._last_payload: Optional[Dict[str, Any]] = None
        self._pixbuf_cache: Dict[str, GdkPixbuf.Pixbuf] = {}

        self.set_title("GenshinTrack HUD")
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_resizable(False)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            self.set_visual(visual)

        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self._css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        # Configurazione Wayland Layer Shell (wlr-layer-shell)
        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "genshintrack-hud")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)

        mon = find_gdk_monitor(target_x=2880)
        if mon:
            GtkLayerShell.set_monitor(self, mon)

        self._apply_css(100, 82)
        self._apply_anchor(anchor, 0, 8)
        self._build_ui()

        # Applica il click-through ad ogni ridimensionamento/realizzazione della finestra
        self.connect("realize", self._apply_click_through)
        self.connect("size-allocate", self._apply_click_through)
        self.connect("configure-event", self._apply_click_through)

        # Avvia il client WebSocket in background
        self.ws_thread = threading.Thread(target=self._ws_worker, daemon=True)
        self.ws_thread.start()

    def _apply_anchor(self, anchor: str, offset_x: int = 0, offset_y: int = 8) -> None:
        key = f"{anchor}_{offset_x}_{offset_y}"
        if key == self.current_anchor_key:
            return
        self.current_anchor_key = key

        # Reset tutti i bordi
        for edge in (
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
        ):
            GtkLayerShell.set_anchor(self, edge, False)
            GtkLayerShell.set_margin(self, edge, 0)

        ox = max(0, int(offset_x))
        oy = max(0, int(offset_y))

        if anchor == "bottom-left":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, oy if oy > 0 else 68)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, ox if ox > 0 else 20)
        elif anchor == "bottom-right":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, oy if oy > 0 else 68)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, ox if ox > 0 else 24)
        elif anchor == "bottom-center":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, oy)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, ox)
        elif anchor == "top-left":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, oy)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, ox if ox > 0 else 280)
        elif anchor == "top-right":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, oy)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, ox if ox > 0 else 24)
        elif anchor == "center-left":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, ox if ox > 0 else 16)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, oy)
        elif anchor == "center-right":
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, ox if ox > 0 else 16)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, oy)
        else:
            # Default: 'top-center'
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, oy)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, ox)

    def _apply_css(self, scale: int = 100, bg_opacity: int = 82) -> None:
        style_key = f"{scale}_{bg_opacity}"
        if style_key == self._current_style_key:
            return
        self._current_style_key = style_key
        self._css_provider.load_from_data(build_dynamic_hud_css(scale=scale, bg_opacity=bg_opacity))

    def _apply_click_through(self, *args: Any) -> bool:
        gdk_win = self.get_window()
        if gdk_win:
            empty_region = cairo.Region()
            gdk_win.input_shape_combine_region(empty_region, 0, 0)
        return False

    def _build_ui(self) -> None:
        self.strip_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.strip_card.get_style_context().add_class("hud-strip")
        self.add(self.strip_card)

        self.status_dot = Gtk.Label(label="●")
        self.status_dot.get_style_context().add_class("status-dot-warn")
        self.status_dot.set_valign(Gtk.Align.CENTER)
        self.strip_card.pack_start(self.status_dot, False, False, 0)

        self.rows_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.strip_card.pack_start(self.rows_container, False, False, 0)

    def _get_icon_pixbuf(self, icon_id: str, size: int = 38) -> Optional[GdkPixbuf.Pixbuf]:
        cache_key = f"{icon_id}_{size}"
        if cache_key in self._pixbuf_cache:
            return self._pixbuf_cache[cache_key]
        icon_file = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "static",
            "icons",
            f"{icon_id}.png",
        )
        if os.path.exists(icon_file):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_file, size, size, True)
                self._pixbuf_cache[cache_key] = pb
                return pb
            except Exception:
                return None
        return None

    def _set_status(self, connected: bool, capture_running: bool) -> bool:
        ctx = self.status_dot.get_style_context()
        ctx.remove_class("status-dot-ok")
        ctx.remove_class("status-dot-warn")
        if connected and capture_running:
            self.status_dot.set_text("●")
            ctx.add_class("status-dot-ok")
        else:
            self.status_dot.set_text("●")
            ctx.add_class("status-dot-warn")
        return False

    def _trigger_autohide_wakeup(self) -> None:
        if self.hud_mode == "hidden":
            self.strip_card.set_opacity(0.0)
            return
        self.strip_card.set_opacity(1.0)
        if self._autohide_timer_id is not None:
            GLib.source_remove(self._autohide_timer_id)
            self._autohide_timer_id = None
        if self.hud_mode == "autohide":
            self._autohide_timer_id = GLib.timeout_add_seconds(self.autohide_sec, self._on_autohide_timeout)

    def _on_autohide_timeout(self) -> bool:
        self._autohide_timer_id = None
        if self.hud_mode == "autohide":
            self.strip_card.set_opacity(0.0)
        return False

    def _clear_loot_highlight(self) -> bool:
        self._loot_timer_id = None
        self._loot_highlight_mat_id = None
        self._loot_highlight_amount = 0
        if self._last_payload is not None:
            self._rebuild_pills(self._last_payload)
        return False

    def _render_state(self, payload: Dict[str, Any]) -> bool:
        self._last_payload = payload
        capture_running = bool(payload.get("capture_running", False))
        self._set_status(connected=True, capture_running=capture_running)

        hud_cfg = payload.get("hud_config") or {}
        self.hud_cfg.update(hud_cfg)

        new_anchor = self.hud_cfg.get("anchor", "top-center")
        new_mode = self.hud_cfg.get("mode", "always")
        self.autohide_sec = max(2, int(self.hud_cfg.get("autohide_sec", 6)))
        scale = max(60, min(180, int(self.hud_cfg.get("scale", 100))))
        bg_opacity = max(0, min(100, int(self.hud_cfg.get("bg_opacity", 82))))
        offset_x = max(0, int(self.hud_cfg.get("offset_x", 0)))
        offset_y = max(0, int(self.hud_cfg.get("offset_y", 8)))

        self._apply_css(scale=scale, bg_opacity=bg_opacity)
        self._apply_anchor(new_anchor, offset_x=offset_x, offset_y=offset_y)

        mode_changed = new_mode != self.hud_mode
        self.hud_mode = new_mode

        msg_type = payload.get("type", "update")
        if msg_type == "loot" and payload.get("loot_event"):
            ev = payload["loot_event"]
            self._loot_highlight_mat_id = ev.get("material_id")
            self._loot_highlight_amount = int(ev.get("amount", 1))
            if self._loot_timer_id is not None:
                GLib.source_remove(self._loot_timer_id)
            self._loot_timer_id = GLib.timeout_add_seconds(4, self._clear_loot_highlight)
            self._trigger_autohide_wakeup()
        elif self.hud_mode == "always":
            self.strip_card.set_opacity(1.0)
        elif self.hud_mode == "hidden":
            self.strip_card.set_opacity(0.0)
        elif self.hud_mode == "autohide":
            if mode_changed or msg_type in ("init", "hud_config", "update"):
                self._trigger_autohide_wakeup()

        self._rebuild_pills(payload)
        return False

    def _rebuild_pills(self, payload: Dict[str, Any]) -> None:
        for child in self.rows_container.get_children():
            self.rows_container.remove(child)

        active_chars: List[Dict[str, Any]] = payload.get("active_characters", [])
        hud_families: List[Dict[str, Any]] = payload.get("hud_families", [])

        orientation = self.hud_cfg.get("orientation", "horizontal")
        grouping = self.hud_cfg.get("grouping", "family")
        max_per_row = 1 if orientation == "vertical" else max(1, int(self.hud_cfg.get("max_per_row", 8)))

        if not active_chars:
            lbl = Gtk.Label(label="Nessun PG/Arma attivo")
            lbl.get_style_context().add_class("hud-empty-lbl")
            self.rows_container.pack_start(lbl, False, False, 0)
        elif not hud_families:
            lbl = Gtk.Label(label="✓ Obiettivi completati!")
            lbl.get_style_context().add_class("tier-count-r2")
            self.rows_container.pack_start(lbl, False, False, 0)
        else:
            # Costruisce la lista di widget (per famiglia oppure singoli materiali)
            pills: List[Gtk.Widget] = []
            if grouping == "individual":
                for fam in hud_families:
                    for t in fam.get("tiers", []):
                        pills.append(self._create_individual_tier_pill(t, fam))
            else:
                for fam in hud_families:
                    pills.append(self._create_family_pill(fam))

            for r_start in range(0, len(pills), max_per_row):
                row_slice = pills[r_start : r_start + max_per_row]
                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                row_box.set_halign(Gtk.Align.START if orientation == "vertical" else Gtk.Align.CENTER)
                for p in row_slice:
                    row_box.pack_start(p, False, False, 0)
                self.rows_container.pack_start(row_box, False, False, 0)

        self.rows_container.show_all()
        self.resize(1, 1)
        self._apply_click_through()

    def _get_scaled_icon_size(self) -> int:
        scale = max(60, min(180, int(self.hud_cfg.get("scale", 100))))
        return max(20, int(round(38 * scale / 100.0)))

    def _create_individual_tier_pill(self, t: Dict[str, Any], fam: Dict[str, Any]) -> Gtk.Widget:
        mat_id = t.get("material_id", "")
        is_loot_hit = mat_id == self._loot_highlight_mat_id
        cur_q = int(t.get("current_qty", 0))
        tgt_q = max(1, int(t.get("target_qty", 1)))
        craft_add = int(t.get("craftable_add", 0)) if self.hud_cfg.get("show_alchemy", True) else 0
        eff_q = cur_q + craft_add
        rarity = max(1, min(5, int(t.get("rarity", 1))))

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pill_ctx = pill.get_style_context()
        if is_loot_hit:
            pill_ctx.add_class("family-pill-loot")
        elif eff_q >= tgt_q and craft_add > 0:
            pill_ctx.add_class("family-pill-craft-ready")
        else:
            pill_ctx.add_class("family-pill")

        icon_sz = self._get_scaled_icon_size()
        pb = self._get_icon_pixbuf(mat_id, size=icon_sz) or self._get_icon_pixbuf(fam.get("icon_id", ""), size=icon_sz)
        if pb:
            img = Gtk.Image.new_from_pixbuf(pb)
            img.set_valign(Gtk.Align.CENTER)
            pill.pack_start(img, False, False, 0)

        t_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        t_col.set_valign(Gtk.Align.CENTER)

        if self.hud_cfg.get("show_names", False):
            name_str = t.get("name_it") or t.get("name_en") or mat_id
            if len(name_str) > 20:
                name_str = name_str[:18] + "…"
            nlbl = Gtk.Label(label=name_str)
            nlbl.get_style_context().add_class("mat-name-lbl")
            nlbl.set_halign(Gtk.Align.START)
            t_col.pack_start(nlbl, False, False, 0)

        top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_line.set_halign(Gtk.Align.CENTER)

        cnt_lbl = Gtk.Label(label=f"{cur_q}/{tgt_q}")
        cnt_lbl.get_style_context().add_class(f"tier-count-r{rarity}")
        top_line.pack_start(cnt_lbl, False, False, 0)

        if craft_add > 0:
            c_lbl = Gtk.Label(label=f"⚗+{craft_add}")
            c_lbl.get_style_context().add_class("craft-bonus-badge")
            top_line.pack_start(c_lbl, False, False, 0)

        if is_loot_hit and self._loot_highlight_amount > 0:
            delta_lbl = Gtk.Label(label=f"+{self._loot_highlight_amount}")
            delta_lbl.get_style_context().add_class("loot-delta-badge")
            top_line.pack_start(delta_lbl, False, False, 0)

        t_col.pack_start(top_line, False, False, 0)

        if self.hud_cfg.get("show_bars", True):
            pbar = Gtk.ProgressBar()
            pbar.set_fraction(min(1.0, eff_q / float(tgt_q)))
            if rarity >= 2:
                pbar.get_style_context().add_class(f"pbar-r{rarity}")
            t_col.pack_start(pbar, False, False, 0)

        pill.pack_start(t_col, False, False, 0)
        return pill

    def _create_family_pill(self, fam: Dict[str, Any]) -> Gtk.Widget:
        tiers: List[Dict[str, Any]] = fam.get("tiers", [])
        all_tids: List[str] = fam.get("all_tier_ids", [])
        is_loot_hit = (
            self._loot_highlight_mat_id in all_tids
            or any(t.get("material_id") == self._loot_highlight_mat_id for t in tiers)
        )
        craft_ready = bool(fam.get("craft_completes_family", False)) and self.hud_cfg.get("show_alchemy", True)

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        pill_ctx = pill.get_style_context()
        if is_loot_hit:
            pill_ctx.add_class("family-pill-loot")
        elif craft_ready:
            pill_ctx.add_class("family-pill-craft-ready")
        else:
            pill_ctx.add_class("family-pill")

        icon_sz = self._get_scaled_icon_size()
        icon_id = fam.get("icon_id") or fam.get("rep_id") or (tiers[0]["material_id"] if tiers else "")
        pb = self._get_icon_pixbuf(icon_id, size=icon_sz)
        if not pb and tiers:
            pb = self._get_icon_pixbuf(tiers[-1]["material_id"], size=icon_sz)
        if pb:
            img = Gtk.Image.new_from_pixbuf(pb)
            img.set_valign(Gtk.Align.CENTER)
            pill.pack_start(img, False, False, 0)

        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        right_col.set_valign(Gtk.Align.CENTER)

        if self.hud_cfg.get("show_names", False):
            fam_name = fam.get("name_it") or fam.get("name_en") or ""
            if len(fam_name) > 22:
                fam_name = fam_name[:20] + "…"
            nlbl = Gtk.Label(label=fam_name)
            nlbl.get_style_context().add_class("mat-name-lbl")
            nlbl.set_halign(Gtk.Align.START)
            right_col.pack_start(nlbl, False, False, 0)

        tiers_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        tiers_box.set_valign(Gtk.Align.CENTER)

        for t in tiers:
            t_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            t_col.set_valign(Gtk.Align.CENTER)

            cur_q = int(t.get("current_qty", 0))
            tgt_q = max(1, int(t.get("target_qty", 1)))
            craft_add = int(t.get("craftable_add", 0)) if self.hud_cfg.get("show_alchemy", True) else 0
            eff_q = cur_q + craft_add
            rarity = max(1, min(5, int(t.get("rarity", 1))))

            top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
            top_line.set_halign(Gtk.Align.CENTER)

            cnt_lbl = Gtk.Label(label=f"{cur_q}/{tgt_q}")
            cnt_lbl.get_style_context().add_class(f"tier-count-r{rarity}")
            top_line.pack_start(cnt_lbl, False, False, 0)

            if craft_add > 0:
                c_lbl = Gtk.Label(label=f"⚗+{craft_add}")
                c_lbl.get_style_context().add_class("craft-bonus-badge")
                top_line.pack_start(c_lbl, False, False, 0)

            if t.get("material_id") == self._loot_highlight_mat_id and self._loot_highlight_amount > 0:
                delta_lbl = Gtk.Label(label=f"+{self._loot_highlight_amount}")
                delta_lbl.get_style_context().add_class("loot-delta-badge")
                top_line.pack_start(delta_lbl, False, False, 0)

            t_col.pack_start(top_line, False, False, 0)

            if self.hud_cfg.get("show_bars", True):
                pbar = Gtk.ProgressBar()
                pbar.set_fraction(min(1.0, eff_q / float(tgt_q)))
                if rarity >= 2:
                    pbar.get_style_context().add_class(f"pbar-r{rarity}")
                t_col.pack_start(pbar, False, False, 0)

            tiers_box.pack_start(t_col, False, False, 0)

        right_col.pack_start(tiers_box, False, False, 0)
        pill.pack_start(right_col, False, False, 0)
        return pill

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
                        GLib.idle_add(self._render_state, data)
            except Exception:
                GLib.idle_add(self._set_status, False, False)
                await asyncio.sleep(2.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="GenshinTrack Wayland HUD Overlay")
    parser.add_argument("--ws", default="ws://127.0.0.1:8000/ws/live", help="URL WebSocket del backend")
    parser.add_argument(
        "--anchor",
        choices=[
            "top-center",
            "top-left",
            "top-right",
            "bottom-center",
            "bottom-left",
            "bottom-right",
            "center-left",
            "center-right",
        ],
        default="top-center",
        help="Posizione dell'overlay sullo schermo (default: top-center)",
    )
    parser.add_argument(
        "--lang",
        choices=["bilingual", "en", "it"],
        default="bilingual",
        help="Lingua nomi materiali nell'HUD",
    )
    args = parser.parse_args()

    win = GenshinHudWindow(ws_url=args.ws, anchor=args.anchor, lang=args.lang)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
