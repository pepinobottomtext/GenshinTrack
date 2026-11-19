"""
Sistema unificato di Lettura Automatica dell'Inventario (Zaino 'B' di Genshin Impact):

Include tutte e 3 le modalità:
  1. Scanner Live Zaino (Click / Scorrimento): mentre scorri o clicchi i materiali nello Zaino (B),
     legge il Nome Esatto nel pannello dettaglio di destra + la Quantità sotto la card selezionata
     nella griglia a sinistra e allinea automaticamente il DB e l'HUD in tempo reale.
  2. Scansione Istantanea Griglia Zaino (1-Click): rileva tutte le card visibili nella griglia dello
     Zaino, riconosce le icone (con priorità ai materiali tracciati nei PG/Armi attivi) e legge
     le quantità sotto ogni card.
  3. Importazione / Esportazione JSON (Formato Standard GOOD / Inventory Kamera / Seelie / Backup).
"""
import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

ICONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
_DATA_DIR = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(_DATA_DIR, "debug_domain")

RARITY_HUE_RANGES = {
    2: (38, 98),    # verde (2★)
    3: (99, 120),   # blu (3★)
    4: (121, 165),  # viola (4★)
    5: (8, 35),     # oro / arancio (5★)
}

ICON_SIZE = 64


def estimate_card_rarity(bgr_square: np.ndarray) -> Optional[int]:
    """Stima la rarità (1★..5★) dal bordo dello sfondo della card nello Zaino."""
    h, w = bgr_square.shape[:2]
    if h < 12 or w < 12:
        return None
    b = max(2, int(min(h, w) * 0.10))
    border = np.concatenate(
        [
            bgr_square[:b, :].reshape(-1, 3),
            bgr_square[h - b :, :].reshape(-1, 3),
            bgr_square[:, :b].reshape(-1, 3),
            bgr_square[:, w - b :].reshape(-1, 3),
        ]
    )
    hsv = cv2.cvtColor(border.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    med_sat = float(np.median(hsv[:, 1]))
    med_val = float(np.median(hsv[:, 2]))

    # 1★ (Grigio/Marrone tenue): bassa saturazione
    if med_sat < 48:
        if 65 <= med_val <= 185:
            return 1
        return None

    sat_mask = hsv[:, 1] > 42
    if np.count_nonzero(sat_mask) < len(hsv) * 0.25:
        return 1
    hue = float(np.median(hsv[sat_mask, 0]))
    for r, (lo, hi) in RARITY_HUE_RANGES.items():
        if lo <= hue <= hi:
            return r
    return None


class InventoryScanner:
    def __init__(
        self,
        ocr_engine: Any,
        matcher: Any,
        materials_provider: Callable[[], List[Dict[str, Any]]],
    ) -> None:
        self.ocr = ocr_engine
        self.matcher = matcher
        self.materials_provider = materials_provider
        self._templates: Dict[str, Tuple[np.ndarray, np.ndarray, int, Dict[str, Any]]] = {}
        self._templates_count = 0
        self._last_live_sync: Dict[str, Tuple[int, float]] = {}

    def _ensure_templates(self) -> None:
        mats = self.materials_provider()
        if len(mats) == self._templates_count and self._templates:
            return
        self._templates.clear()
        for m in mats:
            mid = m["id"]
            path = os.path.join(ICONS_DIR, f"{mid}.png")
            if not os.path.exists(path):
                continue
            img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
            if img is None:
                continue
            if img.ndim == 3 and img.shape[2] == 4:
                alpha = img[:, :, 3]
                bgr = img[:, :, :3]
            else:
                bgr = img[:, :, :3] if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
                alpha = np.full(bgr.shape[:2], 255, np.uint8)
            bgr = cv2.resize(bgr, (ICON_SIZE, ICON_SIZE), interpolation=cv2.INTER_AREA)
            alpha = cv2.resize(alpha, (ICON_SIZE, ICON_SIZE), interpolation=cv2.INTER_AREA)
            mask = (alpha > 150).astype(bool)
            if int(np.count_nonzero(mask)) < 180:
                continue
            lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
            self._templates[mid] = (lab, mask, int(m.get("rarity", 1)), m)
        self._templates_count = len(mats)

    def find_grid_cards(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """
        Trova tutte le card nella griglia dello Zaino (x, top_y, w, strip_bottom_y).
        La griglia dello Zaino occupa la parte sinistra/centrale dello schermo (x < 70%).
        """
        fh, fw = frame.shape[:2]
        grid_w = int(fw * 0.70)
        grid_roi = frame[:, :grid_w]

        small = cv2.resize(grid_roi, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        # Striscia quantità chiara sotto ogni card (beige #E9E5DC).
        # L'apertura morfologica orizzontale (15x2) stacca eventuali bordi bianchi verticali della card selezionata!
        strip_mask = cv2.inRange(hsv, (0, 0, 185), (180, 52, 255))
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 2))
        strip_mask = cv2.morphologyEx(strip_mask, cv2.MORPH_OPEN, horiz_kernel)
        contours, _ = cv2.findContours(strip_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        raw_cards: List[Tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w < 28 or w > 130 or h < 6 or h > 42:
                continue
            ratio = w / float(h)
            if ratio < 2.1 or ratio > 7.8:
                continue
            fill = np.count_nonzero(strip_mask[y : y + h, x : x + w]) / float(w * h)
            if fill < 0.42:
                continue
            top = y - w
            if top < 4:
                continue
            raw_cards.append((x * 2, top * 2, w * 2, (y + h) * 2))

        if not raw_cards:
            return []

        # Filtra per larghezza coerente con la moda delle card della griglia
        widths = sorted(c[2] for c in raw_cards)
        median_w = widths[len(widths) // 2]
        cards = [c for c in raw_cards if abs(c[2] - median_w) <= max(18, int(median_w * 0.18))]

        # Ordina per righe (dall'alto in basso) e colonne (da sinistra a destra)
        cards.sort(key=lambda c: (c[1] // 40, c[0]))
        return cards

    def _selection_score(self, frame: np.ndarray, card: Tuple[int, int, int, int]) -> float:
        """
        Calcola quanto una card nella griglia presenta il bordo luminoso bianco/oro di selezione
        su TUTTI E 4 i lati (quando l'utente ci clicca sopra nello Zaino).
        """
        fh, fw = frame.shape[:2]
        x, top, w, bottom = card
        pad = max(4, int(w * 0.06))
        x1, y1 = max(0, x - pad), max(0, top - pad)
        x2, y2 = min(fw, x + w + pad), min(fh, bottom + pad)
        outer = frame[y1:y2, x1:x2]
        if outer.size == 0:
            return 0.0
        gray = cv2.cvtColor(outer, cv2.COLOR_BGR2GRAY)
        oh, ow = gray.shape[:2]
        sides = [
            gray[:pad, :].ravel(),
            gray[max(0, oh - pad) :, :].ravel(),
            gray[:, :pad].ravel(),
            gray[:, max(0, ow - pad) :].ravel(),
        ]
        ratios = [
            float(np.count_nonzero(s > 225)) / float(len(s))
            for s in sides
            if len(s) > 0
        ]
        if len(ratios) < 4:
            return 0.0
        # La card selezionata ha il bordo bianco su tutti e 4 i lati
        return min(ratios) * 0.65 + (sum(ratios) / 4.0) * 0.35

    def _icon_distance(self, square_bgr: np.ndarray, mat_id: str) -> float:
        self._ensure_templates()
        tpl = self._templates.get(mat_id)
        if not tpl:
            return 999.0
        tpl_lab, mask, _, _ = tpl
        sq = cv2.resize(square_bgr, (ICON_SIZE, ICON_SIZE), interpolation=cv2.INTER_AREA)
        sq_lab = cv2.cvtColor(sq, cv2.COLOR_BGR2LAB).astype(np.float32)
        diff = np.abs(sq_lab[mask] - tpl_lab[mask])
        return float(np.mean(diff[:, 0]) * 0.55 + np.mean(diff[:, 1:]) * 1.45)

    def read_strip_quantity(self, strip_bgr: np.ndarray) -> Optional[int]:
        """Legge il numero nella striscia beige sotto la card."""
        if strip_bgr is None or strip_bgr.size == 0:
            return None
        h, w = strip_bgr.shape[:2]
        margin_x = max(3, int(w * 0.06))
        inner = strip_bgr[:, margin_x : max(margin_x + 8, w - margin_x)]
        gray = cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY)
        row_med = np.median(gray, axis=1)
        beige_ys = np.where(row_med > 185)[0]
        if len(beige_ys) >= 6:
            inner = inner[beige_ys.min() : beige_ys.max() + 1, :]
        try:
            res, _ = self.ocr(inner, use_det=False, use_cls=False)
            text = "".join(r[0] for r in (res or []) if r)
        except Exception:
            text = ""
        text = text.replace("O", "0").replace("o", "0")
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return None
        try:
            val = int(digits)
            if 1 <= val <= 9999:
                return val
        except ValueError:
            pass
        return None

    def read_right_panel_material(self, frame: np.ndarray) -> Optional[Tuple[str, str, float]]:
        """
        Legge il Nome del materiale attualmente selezionato nell'intestazione in alto a destra
        dello Zaino di Genshin Impact (x = 67%..96%, y = 8%..22%).
        """
        fh, fw = frame.shape[:2]
        x1, x2 = int(fw * 0.67), int(fw * 0.96)
        y1, y2 = int(fh * 0.08), int(fh * 0.22)
        header_crop = frame[y1:y2, x1:x2]
        if header_crop.size == 0:
            return None

        gray = cv2.cvtColor(header_crop, cv2.COLOR_BGR2GRAY)
        _, bright = cv2.threshold(gray, 195, 255, cv2.THRESH_BINARY)
        if np.count_nonzero(bright) < 60:
            return None

        try:
            res, _ = self.ocr(header_crop, use_det=True, use_cls=False)
        except Exception:
            return None

        # Prova sia riga per riga sia unendo le prime 2 righe (per nomi lunghi su 2 righe), scegliendo lo score migliore
        lines = sorted((r for r in (res or []) if r and len(r) >= 2), key=lambda r: r[0][0][1])
        texts = [str(r[1]).strip() for r in lines if len(str(r[1]).strip()) >= 3]
        candidates = list(texts)
        if len(texts) >= 2:
            candidates.append(f"{texts[0]} {texts[1]}")

        best_hit: Optional[Tuple[str, str, float]] = None
        for txt in candidates:
            m = self.matcher.match_line(txt, require_qty=False)
            if m and m[3] >= 84.0:
                score = float(m[3])
                if best_hit is None or score > best_hit[2]:
                    best_hit = (m[0], m[1], score)
        return best_hit

    def scan_selected_item_live(self, frame: Optional[np.ndarray]) -> Optional[Dict[str, Any]]:
        """
        Modalità Scanner Live Zaino:
          1. Verifica che ci siano almeno 4 card nella griglia dello Zaino.
          2. Legge il nome esatto del materiale selezionato nel pannello di destra.
          3. Trova la card corrispondente nella griglia (combinando similarità icona + bordo selezione).
          4. Legge la quantità esatta dalla striscia beige della card selezionata.
        """
        if frame is None:
            return None
        cards = self.find_grid_cards(frame)
        if len(cards) < 4:
            return None

        right_mat = self.read_right_panel_material(frame)
        if not right_mat:
            return None
        mat_id, matched_alias, name_score = right_mat

        # Cerca tra le card della griglia quella che corrisponde al materiale selezionato
        best_card = None
        best_combined_score = 999.0
        for c in cards:
            x, top, w, bottom = c
            square = frame[top : top + w, x : x + w]
            if square.size == 0:
                continue
            icon_dist = self._icon_distance(square, mat_id)
            sel_bonus = self._selection_score(frame, c) * 28.0
            combined = icon_dist - sel_bonus
            if combined < best_combined_score:
                best_combined_score = combined
                best_card = c

        if best_card is None:
            return None

        x, top, w, bottom = best_card
        strip = frame[top + w : bottom, x : x + w]
        qty = self.read_strip_quantity(strip)
        if qty is None:
            return None

        now = time.time()
        prev = self._last_live_sync.get(mat_id)
        if prev and prev[0] == qty and (now - prev[1]) < 4.0:
            return None
        self._last_live_sync[mat_id] = (qty, now)

        return {
            "material_id": mat_id,
            "matched_alias": matched_alias,
            "quantity": qty,
            "score": round(name_score, 1),
        }

    def scan_full_grid(
        self,
        frame: Optional[np.ndarray],
        allowed_mat_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Modalità Scansione Pagina Griglia (1-Click):
          - Rileva tutte le card visibili nella griglia dello Zaino.
          - Per la card attualmente selezionata usa il nome letto a destra (100% certo).
          - Per tutte le altre card confronta l'icona con i materiali candidati (`allowed_mat_ids`
            se specificato, es. materiali dei PG/Armi attivi, altrimenti l'intero catalogo).
        """
        if frame is None:
            return {"cards_found": 0, "items": []}

        self._ensure_templates()
        cards = self.find_grid_cards(frame)
        if not cards:
            return {"cards_found": 0, "items": []}

        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            dbg = frame.copy()
            for (x, top, w, bottom) in cards:
                cv2.rectangle(dbg, (x, top), (x + w, bottom), (0, 230, 120), 2)
            cv2.imwrite(os.path.join(DEBUG_DIR, "last_bag_grid.png"), dbg)
        except Exception:
            pass

        # Controlla se c'è un materiale selezionato nel pannello destro
        right_mat = self.read_right_panel_material(frame)
        selected_card_idx: Optional[int] = None
        if right_mat:
            sel_mat_id = right_mat[0]
            best_s = 999.0
            for idx, c in enumerate(cards):
                x, top, w, bottom = c
                sq = frame[top : top + w, x : x + w]
                dist = self._icon_distance(sq, sel_mat_id) - self._selection_score(frame, c) * 28.0
                if dist < best_s:
                    best_s = dist
                    selected_card_idx = idx

        allowed_set = set(allowed_mat_ids) if allowed_mat_ids else None
        detected_items: Dict[str, Dict[str, Any]] = {}

        for idx, (x, top, w, bottom) in enumerate(cards):
            square = frame[top : top + w, x : x + w]
            strip = frame[top + w : bottom, x : x + w]
            if square.size == 0 or strip.size == 0:
                continue

            qty = self.read_strip_quantity(strip)
            if qty is None:
                continue

            matched_id: Optional[str] = None
            match_dist: float = 0.0
            source_type = "icon"

            if idx == selected_card_idx and right_mat:
                matched_id = right_mat[0]
                match_dist = 0.0
                source_type = "right_panel"
            else:
                est_rarity = estimate_card_rarity(square)
                sq = cv2.resize(square, (ICON_SIZE, ICON_SIZE), interpolation=cv2.INTER_AREA)
                sq_lab = cv2.cvtColor(sq, cv2.COLOR_BGR2LAB).astype(np.float32)

                best_candidates: List[Tuple[float, str]] = []
                for mid, (tpl_lab, mask, tpl_rarity, _) in self._templates.items():
                    if allowed_set is not None and mid not in allowed_set:
                        continue
                    if est_rarity is not None and tpl_rarity != est_rarity:
                        continue
                    diff = np.abs(sq_lab[mask] - tpl_lab[mask])
                    score = float(np.mean(diff[:, 0]) * 0.55 + np.mean(diff[:, 1:]) * 1.45)
                    best_candidates.append((score, mid))

                if not best_candidates:
                    continue
                best_candidates.sort()
                top_dist, top_mid = best_candidates[0]
                second_dist = best_candidates[1][0] if len(best_candidates) > 1 else 999.0
                max_dist = 24.5 if allowed_set is not None else 19.5
                if top_dist > max_dist or (len(best_candidates) > 1 and (second_dist - top_dist) < 1.1):
                    continue
                matched_id = top_mid
                match_dist = top_dist

            if not matched_id or matched_id not in self._templates:
                continue

            mat_info = self._templates[matched_id][3]
            # Codifica miniatura della card catturata dallo schermo
            card_crop = frame[top:bottom, x : x + w]
            thumb_b64 = ""
            try:
                thumb_img = cv2.resize(card_crop, (56, 68), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", thumb_img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                if ok:
                    thumb_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
            except Exception:
                pass

            prev = detected_items.get(matched_id)
            if prev is None or match_dist < prev["distance"]:
                detected_items[matched_id] = {
                    "material_id": matched_id,
                    "name_en": mat_info.get("name_en", matched_id),
                    "name_it": mat_info.get("name_it", matched_id),
                    "icon_url": mat_info.get("icon_url", f"/static/icons/{matched_id}.png"),
                    "rarity": int(mat_info.get("rarity", 1)),
                    "old_qty": int(mat_info.get("inventory_qty", 0)),
                    "new_qty": qty,
                    "distance": round(match_dist, 2),
                    "source": source_type,
                    "thumb_b64": thumb_b64,
                }

        return {
            "cards_found": len(cards),
            "items": list(detected_items.values()),
        }

    def read_right_panel_crop(self, header_crop: Optional[np.ndarray]) -> Optional[Tuple[str, str, float]]:
        """Legge il nome del materiale direttamente dal ritaglio dell'intestazione destra dello Zaino."""
        if header_crop is None or header_crop.size == 0:
            return None
        gray = cv2.cvtColor(header_crop, cv2.COLOR_BGR2GRAY)
        _, bright = cv2.threshold(gray, 195, 255, cv2.THRESH_BINARY)
        if np.count_nonzero(bright) < 60:
            return None
        try:
            res, _ = self.ocr(header_crop, use_det=True, use_cls=False)
        except Exception:
            return None
        lines = sorted((r for r in (res or []) if r and len(r) >= 2), key=lambda r: r[0][0][1])
        texts = [str(r[1]).strip() for r in lines if len(str(r[1]).strip()) >= 3]
        candidates = list(texts)
        if len(texts) >= 2:
            candidates.append(f"{texts[0]} {texts[1]}")
        best_hit: Optional[Tuple[str, str, float]] = None
        for txt in candidates:
            m = self.matcher.match_line(txt, require_qty=False)
            if m and m[3] >= 84.0:
                score = float(m[3])
                if best_hit is None or score > best_hit[2]:
                    best_hit = (m[0], m[1], score)
        return best_hit

    def run_auto_click_scan(
        self,
        bag_cap: Any,
        header_cap: Any,
        stop_event: threading.Event,
        scope: str = "all",
        allowed_mat_ids: Optional[List[str]] = None,
        max_pages: int = 1,
        on_item_synced: Optional[Callable[[str, int, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Prende il controllo del mouse e clicca autonomamente in sequenza sulle card dello Zaino ('B'):
          1. Cattura la pagina corrente dello Zaino e rileva tutte le card + le rispettive quantità.
          2. Porta il focus sulla finestra di Genshin Impact e clicca su ciascuna card al centro.
          3. Legge il Nome Esatto nel pannello destro e aggiorna in diretta Database e HUD.
          4. Se l'utente muove manualmente il mouse (>180px di scostamento), si ferma subito (Failsafe).
          5. Se max_pages > 1, scorre alla pagina successiva con la rotellina e ripete.
        """
        self._ensure_templates()
        allowed_set = set(allowed_mat_ids) if (scope == "tracked" and allowed_mat_ids) else None

        sx = int(getattr(bag_cap, "x", 0))
        sy = int(getattr(bag_cap, "y", 0))
        synced_map: Dict[str, int] = {}
        total_clicked = 0
        aborted_by_user = False

        print(f"[AUTO-CLICK] Avvio scansione automatica su superficie ({sx}, {sy}), scope={scope}, max_pages={max_pages}")

        for page_idx in range(max(1, min(12, int(max_pages)))):
            if stop_event.is_set():
                break

            page_frame = bag_cap.capture_roi()
            if page_frame is None:
                print("[AUTO-CLICK] Impossibile catturare la schermata dello Zaino.")
                break

            cards = self.find_grid_cards(page_frame)
            print(f"[AUTO-CLICK] Pagina {page_idx + 1}: rilevate {len(cards)} card nella griglia dello Zaino.")
            if not cards:
                break

            # Pre-legge tutte le quantità dalle strisce pulite prima di muovere il cursore sopra le card
            card_targets: List[Tuple[int, int, int, int, int]] = []
            for (x, top, w, bottom) in cards:
                square = page_frame[top : top + w, x : x + w]
                strip = page_frame[top + w : bottom, x : x + w]
                if square.size == 0 or strip.size == 0:
                    continue
                qty = self.read_strip_quantity(strip)
                if qty is None:
                    # Fallback: se la card ha una striscia valida ma il bordo di selezione ha disturbato la pre-lettura,
                    # riproveremo a leggerla dopo aver cliccato un'altra card o usiamo un crop più stretto
                    inner_s = strip[2 : max(4, strip.shape[0] - 2), max(6, int(w * 0.14)) : max(12, int(w * 0.86))]
                    qty = self.read_strip_quantity(inner_s)
                if qty is None:
                    continue
                card_targets.append((x, top, w, bottom, qty))

            if not card_targets:
                print("[AUTO-CLICK] Nessuna quantità leggibile sotto le card.")
                break

            # Alla prima pagina, attiva il focus sulla finestra di Genshin Impact prima del primo click
            if page_idx == 0:
                fx = sx + card_targets[0][0] + card_targets[0][2] // 2
                fy = sy + card_targets[0][1] + card_targets[0][2] // 2
                AutoClickController.focus_game_window(fx, fy)

            last_target_pos: Optional[Tuple[int, int]] = None
            page_new_items = 0

            for (x, top, w, bottom, qty) in card_targets:
                if stop_event.is_set():
                    break

                # Failsafe: se l'utente ha mosso manualmente il mouse lontano dall'ultima card cliccata, interrompi!
                if last_target_pos is not None:
                    cur_pos = AutoClickController.get_cursor_pos()
                    if cur_pos is not None:
                        dist = ((cur_pos[0] - last_target_pos[0]) ** 2 + (cur_pos[1] - last_target_pos[1]) ** 2) ** 0.5
                        if dist > 190.0:
                            print(f"[AUTO-CLICK] Rilevato movimento manuale del mouse (dist={dist:.0f}px): arresto Failsafe.")
                            aborted_by_user = True
                            stop_event.set()
                            break

                gx = sx + x + w // 2
                gy = sy + top + w // 2
                AutoClickController.move_and_click(gx, gy)
                last_target_pos = AutoClickController.get_cursor_pos() or (gx, gy)
                total_clicked += 1

                # Attende l'aggiornamento del titolo nel pannello destro di Genshin Impact (~150ms)
                time.sleep(0.15)

                if header_cap is not None:
                    h_crop = header_cap.capture_roi()
                    right_mat = self.read_right_panel_crop(h_crop)
                else:
                    full_f = bag_cap.capture_roi()
                    right_mat = self.read_right_panel_material(full_f) if full_f is not None else None

                if not right_mat:
                    continue

                mat_id, matched_alias, _ = right_mat

                if mat_id not in synced_map or synced_map[mat_id] != qty:
                    page_new_items += 1
                synced_map[mat_id] = qty
                if on_item_synced:
                    on_item_synced(mat_id, qty, matched_alias)

            if stop_event.is_set() or page_idx + 1 >= max_pages:
                break

            # Scorre giù di una pagina posizionando il cursore al centro della griglia
            mid_card = card_targets[len(card_targets) // 2]
            scroll_x = sx + mid_card[0] + mid_card[2] // 2
            scroll_y = sy + mid_card[1] + mid_card[2] // 2
            AutoClickController.scroll_down(scroll_x, scroll_y, ticks=10)
            last_target_pos = (scroll_x, scroll_y)
            time.sleep(0.55)
            if page_new_items == 0 and page_idx >= 1:
                break

        return {
            "status": "aborted_by_mouse" if aborted_by_user else "completed",
            "clicked_cards": total_clicked,
            "synced_count": len(synced_map),
            "synced_items": synced_map,
        }


class AutoClickController:
    """
    Controller multipiattaforma per muovere il cursore e cliccare sulle card dello Zaino:
      - Linux Hyprland / Wayland + XWayland: usa `hyprctl dispatch movecursor` + `xdotool`
      - Windows: usa `ctypes.windll.user32` (`SetCursorPos` + `mouse_event`)
    """

    @staticmethod
    def get_cursor_pos() -> Optional[Tuple[int, int]]:
        if sys.platform == "win32":
            try:
                import ctypes

                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                pt = POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                return int(pt.x), int(pt.y)
            except Exception:
                return None

        if shutil.which("hyprctl"):
            try:
                res = subprocess.run(
                    ["hyprctl", "cursorpos"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
                txt = res.stdout.decode("utf-8").strip()
                if "," in txt:
                    parts = txt.split(",")
                    return int(parts[0].strip()), int(parts[1].strip())
            except Exception:
                pass

        if shutil.which("xdotool"):
            try:
                res = subprocess.run(
                    ["xdotool", "getmouselocation", "--shell"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
                vals: Dict[str, int] = {}
                for line in res.stdout.decode("utf-8").splitlines():
                    if "=" in line:
                        k, v = line.split("=", 1)
                        if v.strip().isdigit():
                            vals[k.strip()] = int(v.strip())
                if "X" in vals and "Y" in vals:
                    return vals["X"], vals["Y"]
            except Exception:
                pass
        return None

    @staticmethod
    def focus_game_window(gx: int, gy: int) -> None:
        """
        Porta il focus sulla finestra di Genshin Impact (anche se l'utente ha appena cliccato
        dentro la finestra di GenshinTrack su un altro monitor) e sveglia l'input del mouse.
        """
        has_hypr = sys.platform != "win32" and shutil.which("hyprctl") is not None
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.SetCursorPos(int(gx), int(gy))
                hwnd = ctypes.windll.user32.FindWindowW(None, "Genshin Impact")
                if hwnd:
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        elif has_hypr:
            try:
                subprocess.run(
                    ["hyprctl", "dispatch", "movecursor", f"{int(gx)} {int(gy)}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
                subprocess.run(
                    ["hyprctl", "dispatch", "focuswindow", "title:^(Genshin Impact)$"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
            except Exception:
                pass
        elif sys.platform != "win32" and shutil.which("xdotool"):
            try:
                subprocess.run(
                    ["xdotool", "mousemove", str(int(gx)), str(int(gy))],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
            except Exception:
                pass
        time.sleep(0.08)

    @staticmethod
    def move_and_click(gx: int, gy: int) -> None:
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.SetCursorPos(int(gx), int(gy))
                time.sleep(0.045)
                ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
                time.sleep(0.035)
                ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
            except Exception:
                pass
            return

        has_hypr = shutil.which("hyprctl") is not None
        if has_hypr:
            try:
                subprocess.run(
                    ["hyprctl", "dispatch", "movecursor", f"{int(gx)} {int(gy)}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
            except Exception:
                pass

        if shutil.which("xdotool"):
            try:
                if not has_hypr:
                    subprocess.run(
                        ["xdotool", "mousemove", str(int(gx)), str(int(gy))],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=0.3,
                    )
                # Attende ~3 frame (45ms) affinché l'UI Unity di Genshin registri l'hover sulla nuova card
                time.sleep(0.045)
                # Esegue il click sinistro nella posizione corrente senza sovrascrivere le coordinate Wayland
                subprocess.run(
                    ["xdotool", "mousedown", "1", "sleep", "0.035", "mouseup", "1"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.4,
                )
            except Exception:
                pass

    @staticmethod
    def scroll_down(gx: int, gy: int, ticks: int = 8) -> None:
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.SetCursorPos(int(gx), int(gy))
                for _ in range(ticks):
                    ctypes.windll.user32.mouse_event(0x0800, 0, 0, -120, 0)
                    time.sleep(0.02)
            except Exception:
                pass
            return

        has_hypr = shutil.which("hyprctl") is not None
        if has_hypr:
            try:
                subprocess.run(
                    ["hyprctl", "dispatch", "movecursor", f"{int(gx)} {int(gy)}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.3,
                )
            except Exception:
                pass

        if shutil.which("xdotool"):
            try:
                if not has_hypr:
                    subprocess.run(
                        ["xdotool", "mousemove", str(int(gx)), str(int(gy))],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=0.3,
                    )
                time.sleep(0.03)
                subprocess.run(
                    [
                        "xdotool",
                        "click",
                        "--repeat",
                        str(max(1, int(ticks))),
                        "--delay",
                        "22",
                        "5",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=1.0,
                )
            except Exception:
                pass


def parse_good_or_custom_inventory_json(
    payload: Dict[str, Any],
    all_materials: List[Dict[str, Any]],
) -> List[Tuple[str, int]]:
    """
    Converte un dizionario JSON (formato GOOD 'materials' usato da Inventory Kamera / Artiscan / Seelie,
    oppure backup GenshinTrack 'inventory') in una lista [(material_id, quantity)].
    """
    lookup: Dict[str, str] = {}
    for m in all_materials:
        mid = m["id"]
        lookup[mid.lower()] = mid
        lookup[re.sub(r"[^a-z0-9]", "", mid.lower())] = mid
        for k in ("name_en", "name_it"):
            nm = (m.get(k) or "").strip().lower()
            if nm:
                lookup[nm] = mid
                lookup[re.sub(r"[^a-z0-9]", "", nm)] = mid

    raw_map: Dict[str, Any] = {}
    if isinstance(payload.get("materials"), dict):
        raw_map.update(payload["materials"])
    if isinstance(payload.get("inventory"), dict):
        raw_map.update(payload["inventory"])
    if not raw_map and all(isinstance(v, (int, float)) for v in payload.values() if not isinstance(v, (dict, list))):
        raw_map.update(payload)

    updates: List[Tuple[str, int]] = []
    for raw_key, raw_val in raw_map.items():
        if not isinstance(raw_val, (int, float)):
            continue
        qty = max(0, int(raw_val))
        k_clean = re.sub(r"[^a-z0-9]", "", str(raw_key).lower())
        mid = lookup.get(str(raw_key).lower()) or lookup.get(k_clean)
        if mid:
            updates.append((mid, qty))
    return updates
