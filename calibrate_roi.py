"""
Script di Calibrazione e Test Live (Cattura ROI + Pre-processing + OCR Bilingue EN/IT).

Comandi nella finestra OpenCV:
  - 's': Seleziona manualmente la ROI col mouse tramite `slurp`
  - 'w': Salva le coordinate correnti della ROI in `roi_config.json`
  - 'o': Attiva/Disattiva il test OCR live (RapidOCR + Fuzzy Match EN/IT)
  - Frecce / WASD: Sposta la ROI di 10px
  - 'q' / ESC: Esci
"""
import argparse
import json
import os
import time
from typing import Optional
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from grim_capture import GrimRoiCapture
from materials_db import BilingualMaterialMatcher, MATERIALS_CATALOG

_DATA_DIR = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
os.makedirs(_DATA_DIR, exist_ok=True)
CONFIG_PATH = os.path.join(_DATA_DIR, "roi_config.json")


def load_saved_roi() -> dict:
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_roi(cap: GrimRoiCapture, threshold_val: int) -> None:
    data = {
        "x": cap.x,
        "y": cap.y,
        "width": cap.width,
        "height": cap.height,
        "monitor": cap.monitor,
        "threshold": threshold_val,
    }
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"[CONFIG] ROI salvata in {CONFIG_PATH}: {data}")


def preprocess_for_ocr(frame: np.ndarray, threshold_val: int = 215) -> np.ndarray:
    """
    Motore Ibrido di Binarizzazione Multi-Rarità (1★..5★) per i banner di raccolta di Genshin Impact:
      1. Soglia primaria sul bianco pieno dei caratteri (1★).
      2. Filtro Morfologico Top-Hat (17x17) su scala di grigi: isola i tratti sottili ad alto contrasto locale
         (es. il '× 2', '× 5' nella coda sfumata a destra dei nomi lunghi o durante il fade-in/out e sopra neve).
      3. Canali HSV Multi-Rarità filtrati dal Top-Hat sul canale V (luminosità) e con rimozione delle aree solide
         9x9 (es. cielo, erba, icone): isola con precisione il testo colorato di:
           - 2★ Verde (Schegge elementali / Sliver, mob drop 2★)
           - 3★ Blu (Frammenti elementali / Fragment, mob drop 3★)
           - 4★ Viola/Lilla (Pezzi elementali / Chunk, materiali Boss del Mondo 4★)
           - 5★ Oro/Ambra (Gemme elementali / Gemstone, drop 5★)
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, threshold_val, 255, cv2.THRESH_BINARY)

    k17 = cv2.getStructuringElement(cv2.MORPH_RECT, (17, 17))
    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, k17)
    local_text = ((tophat >= 42) & (gray >= 165)).astype(np.uint8) * 255
    binary = cv2.bitwise_or(binary, local_text)

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    v_ch = hsv[:, :, 2]
    v_tophat = cv2.morphologyEx(v_ch, cv2.MORPH_TOPHAT, k17)
    local_v_mask = (v_tophat >= 28).astype(np.uint8) * 255

    k9 = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    k5 = np.ones((5, 5), np.uint8)

    # 4★ Viola/Lilla (Boss 4★ & Pezzi/Chunk elementali): supporta sia contrasto puro che locale
    purple = cv2.inRange(hsv, (125, 40, 218), (158, 155, 255))
    solid_p = cv2.morphologyEx(purple, cv2.MORPH_OPEN, k9)
    if cv2.countNonZero(solid_p):
        purple = cv2.bitwise_and(purple, cv2.bitwise_not(cv2.dilate(solid_p, k5)))
    binary = cv2.bitwise_or(binary, purple)

    # 2★ Verde (Sliver), 3★ Blu (Fragment), 5★ Oro (Gemstone): protetti da local_v_mask + rimozione aree solide
    # così cielo blu, erba verde o luce solare non generano mai rumore, mentre il testo sopra il banner scuro
    # emerge nitidamente.
    colored_text = cv2.bitwise_or(
        cv2.inRange(hsv, (58, 52, 185), (94, 195, 255)),   # 2★ Verde
        cv2.inRange(hsv, (95, 55, 195), (122, 215, 255)),  # 3★ Blu
    )
    colored_text = cv2.bitwise_or(
        colored_text,
        cv2.inRange(hsv, (12, 85, 210), (34, 225, 255)),   # 5★ Oro/Ambra
    )
    colored_text = cv2.bitwise_and(colored_text, local_v_mask)
    solid_c = cv2.morphologyEx(colored_text, cv2.MORPH_OPEN, k9)
    if cv2.countNonZero(solid_c):
        colored_text = cv2.bitwise_and(colored_text, cv2.bitwise_not(cv2.dilate(solid_c, k5)))
    binary = cv2.bitwise_or(binary, colored_text)

    h, w = binary.shape[:2]
    if h < 220 and w < 450:
        return cv2.resize(binary, (0, 0), fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    return binary


def has_frame_changed(
    prev_binary: Optional[np.ndarray],
    curr_binary: np.ndarray,
    diff_thresh: float = 0.8,
) -> bool:
    """
    Trigger sul TESTO BINARIZZATO (e non sullo sfondo 3D in movimento!):
    Verifica se ci sono pixel bianchi di testo nella ROI e se la maschera del testo
    è cambiata rispetto al controllo precedente.
    """
    bright_ratio = np.count_nonzero(curr_binary > 0) / float(curr_binary.size)
    # Se non c'è quasi nessun pixel bianco o se metà schermo è bianca (es. flash/menu), salta
    if bright_ratio < 0.002 or bright_ratio > 0.35:
        return False
    if prev_binary is None or prev_binary.shape != curr_binary.shape:
        return True
    mean_diff = float(np.mean(cv2.absdiff(prev_binary, curr_binary)))
    return mean_diff >= diff_thresh


def main():
    parser = argparse.ArgumentParser(description="Calibrazione ROI e Test OCR per GenshinTrack")
    parser.add_argument("--slurp", action="store_true", help="Seleziona subito la ROI col mouse usando slurp")
    parser.add_argument("--monitor", default="DP-3", help="Monitor target su Hyprland (default: DP-3)")
    parser.add_argument("--no-ocr", action="store_true", help="Avvia con OCR disabilitato (attivabile con 'o')")
    args = parser.parse_args()

    saved = load_saved_roi()
    threshold_val = int(saved.get("threshold", 210))

    if args.slurp:
        print("Seleziona col mouse l'area delle notifiche di drop...")
        cap = GrimRoiCapture.from_slurp()
    elif all(k in saved for k in ("x", "y", "width", "height")):
        cap = GrimRoiCapture(
            x=saved["x"],
            y=saved["y"],
            width=saved["width"],
            height=saved["height"],
            monitor=saved.get("monitor", args.monitor),
            relative_to_monitor=False,
        )
        print(f"Caricata ROI da {CONFIG_PATH}: {cap.geometry}")
    else:
        cap = GrimRoiCapture(monitor=args.monitor)
        print(
            f"Auto-configurata ROI per {args.monitor} "
            f"({cap.surface['width']}x{cap.surface['height']} @ offset {cap.surface['x']},{cap.surface['y']}): "
            f"{cap.geometry}"
        )

    ocr_enabled = not args.no_ocr
    ocr_engine = RapidOCR()
    matcher = BilingualMaterialMatcher()

    cooldowns: dict[str, float] = {}
    cooldown_sec = 2.5

    prev_gray = None
    last_ocr_time = 0.0
    fps_timer = time.time()
    frames = 0

    print("\n--- Comandi Finestra Anteprima ---")
    print("  [s] Seleziona nuova ROI col mouse (slurp)")
    print("  [w] Salva configurazione ROI in roi_config.json")
    print("  [o] Attiva/Disattiva OCR live")
    print("  [+/-] Regola soglia binarizzazione (attuale: {})".format(threshold_val))
    print("  [q] Esci\n")

    while True:
        frame = cap.capture_roi()
        if frame is None:
            time.sleep(0.02)
            continue

        processed = preprocess_for_ocr(frame, threshold_val=threshold_val)

        now = time.time()
        # Esegui OCR al massimo ~3 volte al secondo e solo se la maschera di testo bianco cambia
        if ocr_enabled and (now - last_ocr_time) >= 0.30:
            if has_frame_changed(prev_gray, processed):
                prev_gray = processed.copy()
                last_ocr_time = now
                ocr_res, _ = ocr_engine(processed)
                if ocr_res:
                    for item in ocr_res:
                        raw_text = item[1]
                        matched = matcher.match_line(raw_text)
                        if matched:
                            mat_id, alias, qty, score = matched
                            if now - cooldowns.get(mat_id, 0.0) >= cooldown_sec:
                                cooldowns[mat_id] = now
                                info = MATERIALS_CATALOG[mat_id]
                                print(
                                    f"[DROP RILEVATO] +{qty} {info['en']} / {info['it']} "
                                    f"(letto: '{raw_text}' -> '{alias}', score: {score:.1f}%)"
                                )

        # Overlay informativo sul frame live
        preview = frame.copy()
        status_txt = f"{cap.geometry} | Thresh:{threshold_val} | OCR:{'ON' if ocr_enabled else 'OFF'}"
        cv2.putText(preview, status_txt, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 255, 0), 1, cv2.LINE_AA)

        cv2.imshow("GenshinTrack - ROI Live", preview)
        cv2.imshow("GenshinTrack - OCR Input (Binarizzato)", processed)

        frames += 1
        if now - fps_timer >= 2.0:
            fps = frames / (now - fps_timer)
            frames = 0
            fps_timer = now

        key = cv2.waitKey(30) & 0xFF
        if key in (ord("q"), 27):
            break
        elif key == ord("s"):
            print("Seleziona la nuova ROI col mouse...")
            try:
                new_cap = GrimRoiCapture.from_slurp()
                cap.set_roi(new_cap.x, new_cap.y, new_cap.width, new_cap.height)
                print(f"Nuova ROI: {cap.geometry}")
            except Exception as e:
                print(f"Selezione annullata: {e}")
        elif key == ord("w"):
            save_roi(cap, threshold_val)
        elif key == ord("o"):
            ocr_enabled = not ocr_enabled
            print(f"OCR live: {'ATTIVO' if ocr_enabled else 'DISATTIVATO'}")
        elif key in (ord("+"), ord("=")):
            threshold_val = min(250, threshold_val + 5)
            print(f"Soglia binarizzazione: {threshold_val}")
        elif key == ord("-"):
            threshold_val = max(120, threshold_val - 5)
            print(f"Soglia binarizzazione: {threshold_val}")

    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
