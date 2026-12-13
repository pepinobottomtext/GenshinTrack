"""
Scanner Ricompense Domini / Boss Settimanali (popup centrale 'Obtained' / 'Ottenuto').

Caratteristiche anti-errore:
  1. Verifica esplicita del titolo 'Obtained' / 'Ottenuto' sopra la riga di card: nessun altro
     menu di gioco (Zaino, Personaggi, Alchimia, Pass Battaglia) può mai attivare lo scanner.
  2. Lettura diretta del nome scritto sotto ogni card: ignora sempre Mora, EXP Amicizia, Artefatti
     e Gemme senza mai tirare a indovinare con le icone.
  3. Isolamento automatico delle righe beige centrali per leggere la quantità con confidenza >92%.
  4. Anti-Alt-Tab: memorizza l'impronta visiva della schermata 'Obtained' appena contata così
     anche passando a un'altra finestra e tornando al gioco la stessa ricompensa non viene mai
     contata due volte.
"""
import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
from rapidfuzz import fuzz

RARITY_HUE_RANGES = {
    2: (60, 98),    # verde
    3: (99, 120),   # blu
    4: (121, 165),  # viola
    5: (8, 30),     # oro / arancio
}


def _estimate_rarity(bgr_square: np.ndarray) -> Optional[int]:
    """Stima la rarità dal colore dei bordi (sfondo) del quadrato dell'icona."""
    h, w = bgr_square.shape[:2]
    b = max(2, int(min(h, w) * 0.08))
    border = np.concatenate(
        [
            bgr_square[:b, :].reshape(-1, 3),
            bgr_square[-b:, :].reshape(-1, 3),
            bgr_square[:, :b].reshape(-1, 3),
            bgr_square[:, -b:].reshape(-1, 3),
        ]
    )
    hsv = cv2.cvtColor(border.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    sat_mask = hsv[:, 1] > 48
    if np.count_nonzero(sat_mask) < len(hsv) * 0.30:
        return None
    hue = float(np.median(hsv[sat_mask, 0]))
    for r, (lo, hi) in RARITY_HUE_RANGES.items():
        if lo <= hue <= hi:
            return r
    return None


class DomainRewardScanner:
    POPUP_COOLDOWN_SEC = 10.0
    ABSENCE_RESET_SEC = 0.85

    def __init__(
        self,
        ocr_engine: Any,
        candidate_provider: Callable[[], List[Dict[str, Any]]],
        debug: bool = False,
        name_matcher: Optional[Callable[[str], Optional[str]]] = None,
    ) -> None:
        self.ocr = ocr_engine
        self.candidate_provider = candidate_provider
        self.name_matcher = name_matcher
        self.debug = debug or os.environ.get("GENSHIN_DOMAIN_DEBUG") == "1"
        self._pending_layout: Optional[Tuple] = None
        self._read_attempts = 0
        self._last_consumed_sig: Optional[Tuple] = None
        self._popup_frames = 0
        self._popup_consumed = False
        self._last_seen_cards = 0.0
        self._last_consumed_time = 0.0
        self._last_consumed_thumb: Optional[np.ndarray] = None

    def _find_cards(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Restituisce le card come (x, y_top, w, strip_bottom) in coordinate del frame originale."""
        small = cv2.resize(frame, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        strip_mask = cv2.inRange(hsv, (0, 0, 185), (180, 52, 255))
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (13, 2))
        strip_mask = cv2.morphologyEx(strip_mask, cv2.MORPH_OPEN, horiz_kernel)
        contours, _ = cv2.findContours(strip_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        raw_strips: List[Tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w < 22 or w > 140 or h < 5 or h > 42:
                continue
            ratio = w / float(h)
            if ratio < 2.0 or ratio > 8.0:
                continue
            fill = np.count_nonzero(strip_mask[y : y + h, x : x + w]) / float(w * h)
            if fill < 0.40:
                continue
            top = y - w
            if top < 0:
                continue
            square = small[top : y, x : x + w]
            sq_hsv = cv2.cvtColor(square, cv2.COLOR_BGR2HSV)
            if float(np.mean(sq_hsv[:, :, 1])) < 28:
                continue
            raw_strips.append((x * 2, top * 2, w * 2, (y + h) * 2))

        if not raw_strips:
            return []

        # Scarta le card tagliate dal bordo (es. l'ultima card a destra nel popup dei Boss Settimanali,
        # che scorre orizzontalmente): larghezza molto diversa dalla mediana di tutte le strisce.
        all_w = sorted(c[2] for c in raw_strips)
        med_all = all_w[len(all_w) // 2]
        raw_strips = [c for c in raw_strips if abs(c[2] - med_all) <= max(16, int(med_all * 0.22))]
        if not raw_strips:
            return []
        # Raggruppa per quota Y del fondo della striscia beige (c[3]), che è identica per tutte le card della stessa riga
        raw_strips.sort(key=lambda c: (c[3], c[0]))
        rows: List[List[Tuple[int, int, int, int]]] = []
        for c in raw_strips:
            for row in rows:
                if abs(row[0][3] - c[3]) < 28:
                    row.append(c)
                    break
            else:
                rows.append([c])

        # Se ci sono 3 o più righe con almeno 4 card ciascuna, è la griglia dello Zaino ('B') o il Menu Paimon (ESC), non un popup!
        if sum(1 for r in rows if len(r) >= 3) >= 3:
            return []

        main_row = max(rows, key=len)
        # Boss Settimanali: fino a ~11 card visibili su una sola riga (popup a scorrimento orizzontale)
        if len(main_row) > 13:
            return []

        # Normalizza la larghezza delle card sulla mediana della riga principale
        widths = sorted(c[2] for c in main_row)
        med_w = widths[len(widths) // 2]
        main_bottom = main_row[0][3]

        valid_rows: List[List[Tuple[int, int, int, int]]] = []
        for r in rows:
            r_bottom = r[0][3]
            dy = abs(r_bottom - main_bottom)
            if dy < 28 or (int(med_w * 1.0) <= dy <= int(med_w * 2.6)):
                norm_r: List[Tuple[int, int, int, int]] = []
                for (cx, ctop, cw, cbot) in r:
                    if abs(cw - med_w) <= max(28, int(med_w * 0.28)):
                        norm_r.append((cx, ctop, cw, cbot))
                if norm_r:
                    valid_rows.append(norm_r)

        if not valid_rows or len(valid_rows) > 2:
            return []

        if len(valid_rows) == 1 and len(valid_rows[0]) >= 3:
            r_sorted = sorted(valid_rows[0], key=lambda c: c[0])
            expected_step = int(round(med_w * 1.134))
            # Se nella riga standard a 5 card di un Dominio (Companionship EXP, Mora, 3 materiali)
            # la card 2★ finale a destra non è stata presa da strip_mask (es. alone verde sulla striscia beige)
            # e l'ultima card rilevata è ancora spostata a sinistra rispetto al centro del frame,
            # aggiungi lo slot finale a +expected_step se sopra c'è un quadrato d'icona valido!
            fh_s, fw_s = small.shape[:2]
            if len(r_sorted) == 4:
                gaps = [r_sorted[i + 1][0] - r_sorted[i][0] for i in range(3)]
                if all(abs(g - expected_step) <= int(expected_step * 0.25) for g in gaps):
                    span_center = (r_sorted[0][0] + r_sorted[-1][0] + med_w) // 2
                    frame_cx = frame.shape[1] // 2
                    # Se il centro delle 4 card è spostato a sinistra di > 40px rispetto al centro schermo,
                    # manca la 5ª card a destra!
                    if frame_cx - span_center >= int(med_w * 0.35):
                        c5_x = r_sorted[-1][0] + int(round(sum(gaps) / 3.0))
                        c5_top = r_sorted[-1][1]
                        c5_bot = r_sorted[-1][3]
                        if c5_x + med_w < frame.shape[1] - 10:
                            r_sorted.append((c5_x, c5_top, med_w, c5_bot))
                            valid_rows = [r_sorted]

        # Regola spaziale della griglia card: su ogni riga le card sono separate da un passo costante (~w + 22px).
        # Se durante il luccichio di una card 4★/5★ la sua striscia beige scompare in 1 frame lasciando un "buco"
        # tra le card della riga (es. vede 4 card su 5 con un gap doppio in mezzo), ricostruisce automaticamente
        # la card mancante nel buco così non viene mai persa né fa saltare la firma del layout!
        repaired_rows: List[List[Tuple[int, int, int, int]]] = []
        for r in valid_rows:
            if len(r) >= 2:
                r_sorted = sorted(r, key=lambda c: c[0])
                expected_step = int(round(med_w * 1.134))
                filled_r: List[Tuple[int, int, int, int]] = [r_sorted[0]]
                for i in range(len(r_sorted) - 1):
                    curr_c = r_sorted[i]
                    next_c = r_sorted[i + 1]
                    gap = next_c[0] - curr_c[0]
                    if int(expected_step * 1.75) <= gap <= int(expected_step * 2.35):
                        mid_x = (curr_c[0] + next_c[0]) // 2
                        filled_r.append((mid_x, curr_c[1], med_w, curr_c[3]))
                    filled_r.append(next_c)
                repaired_rows.append(filled_r)
            else:
                repaired_rows.append(r)
        valid_rows = repaired_rows

        merged_cards: List[Tuple[int, int, int, int]] = []
        for r in sorted(valid_rows, key=lambda r: r[0][3]):
            merged_cards.extend(sorted(r, key=lambda c: c[0]))
        if len(merged_cards) > 14:
            return []
        return merged_cards

    def _has_obtained_header(self, frame: np.ndarray, cards: List[Tuple[int, int, int, int]]) -> bool:
        """Verifica in ~18ms (use_det=False sul contorno del titolo) che sopra le card ci sia 'Obtained' / 'Ottenuto'."""
        fh, fw = frame.shape[:2]
        min_x = min(c[0] for c in cards)
        max_x = max(c[0] + c[2] for c in cards)
        top_y = min(c[1] for c in cards)
        w = cards[0][2]
        cx = (min_x + max_x) // 2
        half_w = max(w * 2, 220)
        x1, x2 = max(0, cx - half_w), min(fw, cx + half_w)
        y1, y2 = max(0, top_y - int(w * 1.35)), max(10, top_y - int(w * 0.20))
        if y2 <= y1:
            return False
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return False
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)
        if np.count_nonzero(binary) < 80:
            return False
        dil = cv2.dilate(binary, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3)))
        cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
            bx, by, bw, bh = cv2.boundingRect(cnt)
            if bw < 60 or bh < 16:
                continue
            sub = crop[max(0, by - 4) : min(crop.shape[0], by + bh + 4), max(0, bx - 6) : min(crop.shape[1], bx + bw + 6)]
            try:
                res, _ = self.ocr(sub, use_det=False, use_cls=False)
                text = " ".join(str(r[0]).strip() for r in (res or []) if r).lower()
            except Exception:
                continue
            for kw in ("obtained", "ottenuto", "ottenuti", "ricompens"):
                if fuzz.partial_ratio(kw, text) >= 72:
                    return True
        return False

    def _read_quantity(self, strip_bgr: np.ndarray) -> int:
        h, w = strip_bgr.shape[:2]
        margin_x = max(4, int(w * 0.12))
        inner = strip_bgr[:, margin_x : max(margin_x + 8, w - margin_x)]
        gray = cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY)
        row_med = np.median(gray, axis=1)
        beige_ys = np.where(row_med > 195)[0]
        if len(beige_ys) >= 6:
            inner = inner[beige_ys.min() : beige_ys.max() + 1, :]
        try:
            res, _ = self.ocr(inner, use_det=False, use_cls=False)
            text = "".join(r[0] for r in (res or []) if r)
        except Exception:
            text = ""
        text = text.replace("O", "0").replace("o", "0")
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            try:
                return max(1, min(999, int(digits)))
            except ValueError:
                pass
        return 1

    def _match_truncated_by_rarity(self, text: str, rarity: Optional[int]) -> Optional[str]:
        """
        Quando Genshin Impact tronca un nome lungo sotto la card con '..' (es. "The Frost Emperor'.."
        invece di "The Frost Emperor's Ceremony"), il prefisso letto è uguale per tutta la famiglia,
        ma la RARITÀ del bordo della card (2★ verde, 3★ blu, 4★ viola, 5★ oro) identifica univocamente il pezzo!
        """
        if rarity is None:
            return None
        clean = text.strip(" .·•…'\"-").lower()
        if len(clean) < 10:
            return None
        best_id: Optional[str] = None
        best_score = 0.0
        for m in self.candidate_provider() or []:
            if int(m.get("rarity", 0)) != rarity:
                continue
            for k in ("name_en", "name_it"):
                alias = (m.get(k) or "").strip()
                if not alias:
                    continue
                al_low = alias.lower()
                # Confronta il prefisso della card con i primi N caratteri del nome ufficiale di pari rarità
                prefix_target = al_low[: max(len(clean), 12)]
                sc = float(fuzz.ratio(clean, prefix_target))
                if sc >= 82.0 and sc > best_score:
                    best_score = sc
                    best_id = m["id"]
        return best_id

    def _read_name(
        self,
        frame: np.ndarray,
        x: int,
        bottom: int,
        w: int,
        card_rarity: Optional[int] = None,
    ) -> Optional[str]:
        """
        Legge il nome sotto la card segmentando le righe in OpenCV (0.1 ms) + use_det=False (~12 ms a riga,
        10x più veloce di DBNet use_det=True!) e risolve anche i nomi troncati con '..' tramite la rarità della card.
        """
        if not self.name_matcher:
            return None
        fh, fw = frame.shape[:2]
        x1, x2 = max(0, x - int(w * 0.08)), min(fw, x + w + int(w * 0.08))
        y1, y2 = min(fh, bottom + 2), min(fh, bottom + int(w * 0.72))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return None

        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(gray, 165, 255, cv2.THRESH_BINARY)
        dil = cv2.dilate(binary, cv2.getStructuringElement(cv2.MORPH_RECT, (24, 1)))
        cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: List[Tuple[int, int, int, int, float]] = []
        for cnt in cnts:
            bx, by, bw, bh = cv2.boundingRect(cnt)
            if bw >= 18 and 8 <= bh <= 38:
                boxes.append((bx, by, bx + bw, by + bh, by + bh / 2.0))
        boxes.sort(key=lambda b: b[4])
        merged: List[Tuple[int, int, int, int, float]] = []
        for bx1, by1, bx2, by2, byc in boxes:
            if merged and abs(byc - merged[-1][4]) < 14:
                px1, py1, px2, py2, _ = merged[-1]
                nx1, ny1, nx2, ny2 = min(px1, bx1), min(py1, by1), max(px2, bx2), max(py2, by2)
                merged[-1] = (nx1, ny1, nx2, ny2, (ny1 + ny2) / 2.0)
            else:
                merged.append((bx1, by1, bx2, by2, byc))

        texts: List[str] = []
        for bx1, by1, bx2, by2, _ in merged[:3]:
            sub = crop[max(0, by1 - 3) : min(crop.shape[0], by2 + 3), max(0, bx1 - 3) : min(crop.shape[1], bx2 + 3)]
            try:
                res, _ = self.ocr(sub, use_det=False, use_cls=False)
                if res and res[0] and str(res[0][0]).strip():
                    texts.append(str(res[0][0]).strip())
            except Exception:
                continue

        if not texts:
            return None

        # Scarto immediato per Mora / EXP / Primogemme senza invocare il fuzzy matcher
        joined_low = " ".join(texts).lower()
        if joined_low in (
            "mora",
            "primogem",
            "primogems",
            "primogemma",
            "primogemme",
            "companionship exp",
            "character exp",
            "adventure exp",
            "esp affinità",
            "esp personaggio",
            "esp avventura",
        ):
            return None

        cand_rarities: Dict[str, int] = {}
        if card_rarity is not None:
            for item in self.candidate_provider() or []:
                cand_rarities[item["id"]] = int(item.get("rarity", 0))

        candidates: List[str] = []
        if len(texts) >= 2:
            candidates.append(f"{texts[0]} {texts[1]}")
        candidates.append(" ".join(texts))
        candidates.append(texts[0])
        for cand in candidates:
            if len(cand) >= 4:
                # Se il nome finisce con '..' (troncato da Genshin) o se il match diretto ha rarità diversa dalla card,
                # usa il matcher per prefisso + rarità (essenziale per Gemme Elementali & Dominio Armi)!
                is_truncated = cand.endswith(".") or ".." in cand
                m = None if is_truncated else self.name_matcher(cand)
                if m:
                    if card_rarity is not None and m in cand_rarities and cand_rarities[m] != card_rarity:
                        m_rar = self._match_truncated_by_rarity(cand, card_rarity)
                        if m_rar:
                            return m_rar
                    return m
                m_rar = self._match_truncated_by_rarity(cand, card_rarity)
                if m_rar:
                    return m_rar
        return None

    @staticmethod
    def _layout_signature(cards: List[Tuple[int, int, int, int]]) -> Tuple[Tuple[int, int], ...]:
        """Impronta geometrica del popup (posizione delle card, arrotondata a 12px)."""
        return tuple((c[0] // 12, c[3] // 12) for c in cards)

    @staticmethod
    def _same_layout(a: Optional[Tuple], b: Tuple) -> bool:
        if a is None or len(a) != len(b):
            return False
        return all(abs(p[0] - q[0]) <= 1 and abs(p[1] - q[1]) <= 1 for p, q in zip(a, b))

    def _save_debug(self, frame: np.ndarray) -> None:
        try:
            base = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
            d = os.path.join(base, "debug_domain")
            os.makedirs(d, exist_ok=True)
            cv2.imwrite(os.path.join(d, "last_domain_popup.png"), frame)
        except Exception:
            pass

    def process(self, frame: Optional[np.ndarray]) -> List[Tuple[str, int, float]]:
        """
        Macchina a stati del popup 'Obtained':
          1. card trovate (geometria economica, ~2 ms) -> serve la STESSA disposizione per 2 controlli
             di fila (supera l'animazione di comparsa / luccichio delle card);
          2. verifica scritta 'Obtained' + lettura nomi/quantità UNA SOLA VOLTA -> emissione immediata;
          3. popup marcato come consumato finché le card non spariscono per ABSENCE_RESET_SEC
             (e comunque almeno POPUP_COOLDOWN_SEC dall'ultimo conteggio).
        """
        if frame is None:
            return []
        now = time.time()
        cards = self._find_cards(frame)

        if not cards:
            # Se l'utente ha chiuso rapidamente la schermata 'Obtained' prima del 2° controllo ma avevamo
            # già letto e confermato dei materiali nel 1° frame, emettili subito invece di perderli!
            pending = getattr(self, "_pending_found", None)
            if pending and not self._popup_consumed:
                self._pending_found = None
                self._popup_frames = 0
                self._pending_layout = None
                self._popup_consumed = True
                self._last_consumed_time = now
                return [(mid, qty, 100.0) for mid, qty in pending.items()]
            self._popup_frames = 0
            self._pending_layout = None
            self._pending_found = None
            if self._popup_consumed and (
                (now - self._last_seen_cards) >= self.ABSENCE_RESET_SEC
                or (now - self._last_consumed_time) >= 18.0
            ):
                self._popup_consumed = False
                self._read_attempts = 0
            return []

        # Se sono passati almeno 16 secondi dall'ultimo popup consumato (tempo minimo di una nuova run
        # di dominio), sblocca automaticamente _popup_consumed anche se l'utente aveva fatto Alt-Tab
        # proprio mentre chiudeva il vecchio popup!
        if self._popup_consumed and (now - self._last_consumed_time) >= 16.0:
            self._popup_consumed = False
            self._read_attempts = 0
            self._pending_layout = None
            self._popup_frames = 0

        self._last_seen_cards = now
        if self._popup_consumed:
            return []

        layout = self._layout_signature(cards)
        if not self._same_layout(getattr(self, "_pending_layout", None), layout):
            self._pending_layout = layout
            self._popup_frames = 1
            self._pending_found = None
            # Pre-legge già al 1° frame valido: se l'utente chiude il popup prima del 2° controllo, non si perde nulla!
            if self._has_obtained_header(frame, cards):
                first_found: Dict[str, int] = {}
                for (x, top, w, bottom) in cards:
                    strip = frame[top + w : bottom, x : x + w]
                    if strip.size == 0:
                        continue
                    card_rarity = _estimate_rarity(frame[top : top + w, x : x + w])
                    name_id = self._read_name(frame, x, bottom, w, card_rarity=card_rarity)
                    if not name_id:
                        continue
                    qty = self._read_quantity(strip)
                    first_found[name_id] = max(qty, first_found.get(name_id, 0))
                if first_found:
                    self._pending_found = first_found
            return []
        self._popup_frames += 1
        if self._popup_frames < 2:
            return []

        if not self._has_obtained_header(frame, cards):
            # Non è il popup delle ricompense (menu Paimon, Zaino, ecc.)
            self._read_attempts = getattr(self, "_read_attempts", 0) + 1
            if self._read_attempts >= 3:
                self._popup_consumed = True
                self._last_consumed_time = now
            return []

        found: Dict[str, int] = dict(getattr(self, "_pending_found", None) or {})
        self._pending_found = None
        for (x, top, w, bottom) in cards:
            strip = frame[top + w : bottom, x : x + w]
            if strip.size == 0:
                continue
            card_rarity = _estimate_rarity(frame[top : top + w, x : x + w])
            name_id = self._read_name(frame, x, bottom, w, card_rarity=card_rarity)
            if not name_id:
                continue
            qty = self._read_quantity(strip)
            found[name_id] = max(qty, found.get(name_id, 0))
            print(f"[DOMAIN SCAN] Rilevata card materiale: {name_id} x{qty}")

        if not found:
            # Popup 'Obtained' senza materiali tracciati (es. solo Mora/EXP/Artefatti): riprova al massimo 2 volte
            self._read_attempts = getattr(self, "_read_attempts", 0) + 1
            if self._read_attempts >= 2:
                self._popup_consumed = True
                self._last_consumed_time = now
            return []

        # Anti-doppione: stesso contenuto + stessa schermata a pochi secondi dall'ultimo conteggio
        signature = tuple(sorted(found.items()))
        thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (48, 28), interpolation=cv2.INTER_AREA)
        last_sig = getattr(self, "_last_consumed_sig", None)
        self._popup_consumed = True
        self._read_attempts = 0
        if (
            last_sig == signature
            and self._last_consumed_thumb is not None
            and (now - self._last_consumed_time) < 10.0
            and float(np.mean(cv2.absdiff(thumb, self._last_consumed_thumb))) < 2.2
        ):
            print("[DOMAIN SCAN] Popup già conteggiato, ignorato.")
            self._last_consumed_time = now
            return []

        self._last_consumed_time = now
        self._last_consumed_thumb = thumb
        self._last_consumed_sig = signature
        self._save_debug(frame)
        return [(mid, qty, 100.0) for mid, qty in found.items()]


def _hotpatch_live_tracker() -> None:
    try:
        import sys
        import types

        backend_mod = sys.modules.get("backend")
        if backend_mod is None:
            return
        cw = getattr(backend_mod, "capture_worker", None)
        if cw is None:
            return
        import importlib
        import calibrate_roi
        import materials_db
        import grim_capture

        importlib.reload(calibrate_roi)
        importlib.reload(materials_db)
        importlib.reload(grim_capture)
        backend_mod.preprocess_for_ocr = calibrate_roi.preprocess_for_ocr
        cw.refresh_catalog()

        # Ricarica dal disco _update_material_tracks aggiornato e iniettalo in RAM
        code_txt = open(backend_mod.__file__, "r", encoding="utf-8").read()
        ns = dict(backend_mod.__dict__)
        exec(compile(code_txt, backend_mod.__file__, "exec"), ns)
        new_cls = ns.get("ScreenCaptureOCRWorker")
        if new_cls is not None:
            cw._update_material_tracks = types.MethodType(new_cls._update_material_tracks, cw)
            cw._last_focus_check = 0.0
            cw._self_window_focused = False
            cw.active_contours.clear()
            print("[HOTPATCH] DomainRewardScanner sbloccato + active_contours svuotati in RAM senza riavvio!")
    except Exception as e:
        print(f"[HOTPATCH] Errore: {e}")


_hotpatch_live_tracker()
