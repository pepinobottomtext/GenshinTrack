"""
Database bilingue (Inglese + Italiano) dei materiali di Genshin Impact (aggiornato alla v7.2)
e modulo di Fuzzy Matching per il riconoscimento da OCR.
Include esclusivamente materiali per migliorare Personaggi e Armi:
  - local_specialty (Specialità Locali fino a Natlan, Nod-Krai, Snezhnaya)
  - mob_drop (Drop Comuni ed Elite per PG e Armi)
  - boss (Materiali Boss del mondo e Settimanali per PG)
  - weapon_material (Materiali Dominio Ascensione Armi)
  - talent (Libri e Materiali Talenti)
"""
import json
import os
import re
from typing import Dict, List, Optional, Tuple
from rapidfuzz import fuzz, process

import shutil

_BUNDLE_CATALOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "genshin_7_2_catalog.json")
_DATA_DIR = os.environ.get("GENSHINTRACK_DATA_DIR")
if _DATA_DIR:
    os.makedirs(_DATA_DIR, exist_ok=True)
    CATALOG_JSON_PATH = os.path.join(_DATA_DIR, "genshin_7_2_catalog.json")
    if os.path.exists(_BUNDLE_CATALOG_PATH):
        _should_refresh_cat = (
            not os.path.exists(CATALOG_JSON_PATH)
            or os.path.getsize(_BUNDLE_CATALOG_PATH) > os.path.getsize(CATALOG_JSON_PATH)
            or os.path.getmtime(_BUNDLE_CATALOG_PATH) > os.path.getmtime(CATALOG_JSON_PATH)
        )
        if _should_refresh_cat:
            try:
                shutil.copy2(_BUNDLE_CATALOG_PATH, CATALOG_JSON_PATH)
            except Exception:
                CATALOG_JSON_PATH = _BUNDLE_CATALOG_PATH
else:
    CATALOG_JSON_PATH = _BUNDLE_CATALOG_PATH


def load_catalog_from_json() -> Dict[str, Dict[str, str]]:
    if os.path.exists(CATALOG_JSON_PATH):
        try:
            with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("materials", {})
        except Exception:
            pass
    return {}


MATERIALS_CATALOG: Dict[str, Dict[str, str]] = load_catalog_from_json()


class BilingualMaterialMatcher:
    """
    Esegue il fuzzy matching del testo OCR sia contro i nomi in Inglese sia in Italiano,
    restituendo l'ID canonico del materiale e la quantità raccolta.
    """

    def __init__(self, catalog: Optional[Dict[str, Dict[str, str]]] = None, score_cutoff: float = 78.0):
        self.catalog = catalog or MATERIALS_CATALOG
        self.score_cutoff = score_cutoff
        self.alias_to_id: Dict[str, str] = {}
        self.full_alias_len: Dict[str, int] = {}
        sub_candidates: Dict[str, List[Tuple[str, int]]] = {}
        for mat_id, info in self.catalog.items():
            cat = info.get("category", "")
            for lang in ("en", "it"):
                alias = info.get(lang, "").strip()
                if alias:
                    self.alias_to_id[alias] = mat_id
                    self.full_alias_len[alias] = len(alias)
                    # Genera anche sotto-alias robusti ai tagli sia a destra sia a sinistra!
                    # (es. 'SSymbiotic Chimeric Nuc' o 'mbiotic Chimeric Nucleus' -> 'Symbiotic Chimeric Nucleus')
                    # Per le gemme elementali (category == "gem"), il suffisso EN (Sliver/Fragment/Chunk/Gemstone)
                    # e il prefisso IT (Scheggia/Frammento/Pezzo/Gemma) distinguono i 4 tier: tronchiamo al massimo
                    # di 2-3 caratteri sul lato non discriminante per non confondere mai i tier!
                    if cat == "gem":
                        if lang == "en" and len(alias) >= 20:
                            for trim_r in (2, 3):
                                sub = alias[:-trim_r].strip()
                                if len(sub) >= 15:
                                    sub_candidates.setdefault(sub, []).append((mat_id, len(alias)))
                            sub_l = alias[2:].strip()
                            if len(sub_l) >= 15:
                                sub_candidates.setdefault(sub_l, []).append((mat_id, len(alias)))
                        elif lang == "it" and len(alias) >= 20:
                            for trim_r in (2, 4):
                                sub = alias[:-trim_r].strip()
                                if len(sub) >= 15:
                                    sub_candidates.setdefault(sub, []).append((mat_id, len(alias)))
                    elif len(alias) >= 18:
                        for trim_r in (3, 6, 9):
                            sub = alias[:-trim_r].strip()
                            if len(sub) >= 13:
                                sub_candidates.setdefault(sub, []).append((mat_id, len(alias)))
                        for trim_l in (2, 4):
                            sub_l = alias[trim_l:].strip()
                            if len(sub_l) >= 13:
                                sub_candidates.setdefault(sub_l, []).append((mat_id, len(alias)))

        # Aggiunge solo i sotto-alias univoci (nessuna collisione tra due materiali diversi!)
        for sub, entries in sub_candidates.items():
            if sub in self.alias_to_id:
                continue
            unique_ids = {m_id for m_id, _ in entries}
            if len(unique_ids) == 1:
                m_id, orig_l = entries[0]
                self.alias_to_id[sub] = m_id
                self.full_alias_len[sub] = orig_l
        self.choices: List[str] = list(self.alias_to_id.keys())

    def match_line(self, raw_line: str, require_qty: bool = True) -> Optional[Tuple[str, str, int, float]]:
        """
        Analizza una riga OCR.
        Restituisce (material_id, matched_alias, quantity, score) oppure None.
        """
        text = raw_line.strip()
        if len(text) < 4:
            return None

        qty = 1
        # Estrae la quantità in fondo alla riga anche quando il simbolo '×' o lo spazio sparisce
        # (es. 'Hollow Root of Life 3', '→·Chimeric Core2', 'Golden Fern1', 'Chimeric Core  5 /').
        qty_match = re.search(
            r"(?:[+x×:•·~\"'\-]\s*|\s+|(?<=[A-Za-zà-ú]))(\d{1,2})\s*[^A-Za-z0-9]*$",
            text,
            re.IGNORECASE,
        )
        if qty_match:
            try:
                raw_q_str = qty_match.group(1)
                parsed_q = int(raw_q_str)
                # Un singolo banner di drop overworld/mob/boss in Genshin Impact non supera MAI 9 pezzi
                # (1 per fiori/specialità, 1..8 per mob/minerali, 2..3 per boss).
                # Se l'OCR legge 2 cifre perché un puntino/riflesso a destra della cifra (es. '× 2 |' -> '21',
                # o '1 7' -> '17') si è attaccato alla cifra, prendi solo la PRIMA cifra reale!
                if parsed_q > 9 and len(raw_q_str) >= 2:
                    parsed_q = int(raw_q_str[0])
                if 1 <= parsed_q <= 9:
                    qty = parsed_q
            except ValueError:
                qty = 1

        # Rimuovi suffissi quantità (es. '× 1', ' 3', 'Core2' -> 'Core') e simboli di bordo
        clean_name = re.sub(
            r"(?:[\s\-+x×•·:.,;\"'`~|()\[\]#/\\*]*\d{1,2}\s*[^A-Za-z0-9]*)$",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        clean_name = re.sub(
            r"^[+x×\d\s\-_•·:.,;\"'`~|()\[\]#/\\]+|[+x×\d\s\-_•·:.,;\"'`~|()\[\]#/\\]+$",
            "",
            clean_name,
        ).strip()

        # Rimuovi eventuale singolo carattere o prefisso doppio iniziale generato dal bordo dell'icona a sinistra
        # es. 'S Fairy Wormwood' -> 'Fairy Wormwood', 'SSymbiotic...' -> 'Symbiotic...', 'MKrlstalfold' -> 'Krlstalfold'
        clean_name = re.sub(r"^[A-Za-z]\s+(?=[A-ZÀ-Úa-zà-ú]{3,})", "", clean_name).strip()
        clean_name = re.sub(r"^[A-Za-z](?=[A-Z][a-z]{2,})", "", clean_name).strip()

        if len(clean_name) < 4 or len(clean_name) > 46:
            return None

        res = process.extractOne(
            clean_name,
            self.choices,
            scorer=fuzz.ratio,
            score_cutoff=self.score_cutoff,
        )
        if not res:
            return None

        matched_alias, score, _ = res
        orig_len = self.full_alias_len.get(matched_alias, len(matched_alias))
        # Nei banner di raccolta reali di Genshin Impact c'è SEMPRE la quantità finale (es. 'Flockingweed × 1',
        # 'Accreted Mass 1', 'Chimeric Core 2'). Solo i materiali col nome molto lungo (>= 19 caratteri,
        # es. 'Ethereal Glimmershard', 'Symbiotic Chimeric Nucleus') possono avere il numero tagliato dal box.
        # Se un nome corto (< 19 caratteri) compare SENZA numero, è l'etichetta 3D dell'oggetto a terra prima di premere F!
        if require_qty and qty_match is None and orig_len < 19:
            return None

        mat_id = self.alias_to_id[matched_alias]
        canonical_name = self.catalog.get(mat_id, {}).get("en", matched_alias)
        return mat_id, canonical_name, qty, float(score)
