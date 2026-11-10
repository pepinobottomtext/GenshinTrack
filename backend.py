"""
Backend Demone (FastAPI + SQLite + WebSocket + Thread di Cattura OCR su Wayland) — Aggiornato a Genshin 7.2.

Espone:
  - GET  /api/tracker/active              -> Personaggi/Armi attivi e progressi materiali
  - GET  /api/characters                  -> Tutti i Personaggi e Armi 5★ tracciati
  - POST /api/characters                  -> Crea o aggiorna un PG o Arma 5★ (ufficiale o custom)
  - PATCH /api/characters/{id}/toggle     -> Attiva/disattiva visualizzazione su HUD
  - DELETE /api/characters/{id}           -> Rimuove un PG o Arma
  - PATCH /api/goals/{goal_id}            -> Aggiorna progresso di un singolo materiale
  - GET  /api/official-characters         -> Lista completa PG rilasciati fino alla 7.2
  - GET  /api/official-characters/{query} -> Template materiali e avatar per PG ufficiale 7.2
  - GET  /api/official-weapons            -> Lista completa Armi 5★ rilasciate fino alla 7.2
  - GET  /api/official-weapons/{query}    -> Template materiali e icona per Arma 5★ ufficiale 7.2
  - GET  /api/materials                   -> Catalogo 483 materiali potenziamento PG/Armi (v7.2)
  - POST /api/materials                   -> Aggiunge un materiale custom/ufficiale
  - PUT  /api/inventory/{mat_id}          -> Imposta manualmente la quantità posseduta
  - POST /api/loot                        -> Registra o simula un drop
  - GET  /api/loot/recent                 -> Ultimi drop registrati
  - POST /api/capture/toggle              -> Attiva/mette in pausa lo screen capture OCR
  - WS   /ws/live                         -> Stream tempo reale per HUD Overlay e WebApp
"""
import argparse
import asyncio
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Set

# Limita i thread di OpenMP/ONNX/OpenCV per non sottrarre mai core a Genshin Impact
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

import cv2
import numpy as np
import uvicorn

cv2.setNumThreads(1)
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from rapidocr_onnxruntime import RapidOCR

from calibrate_roi import CONFIG_PATH, has_frame_changed, load_saved_roi, preprocess_for_ocr
from capture_adapter import create_platform_capture, interactive_select_roi_and_save
from database import TrackerDatabase
from materials_db import CATALOG_JSON_PATH, BilingualMaterialMatcher

db = TrackerDatabase()


def load_v72_catalog() -> Dict[str, Any]:
    if os.path.exists(CATALOG_JSON_PATH):
        with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"version": "7.2", "materials": {}, "id_to_slug": {}, "characters": [], "weapons_5": []}


V72_CATALOG = load_v72_catalog()


class GoalInput(BaseModel):
    material_id: str
    target_qty: int = Field(default=168, ge=1)
    current_qty: int = Field(default=0, ge=0)


class CharacterPresetInput(BaseModel):
    name: str
    entry_type: str = "character"  # 'character' | 'weapon'
    is_custom: bool = True
    active: bool = True
    avatar_url: str = ""
    goals: List[GoalInput]


class GoalUpdateInput(BaseModel):
    current_qty: int = Field(ge=0)
    target_qty: Optional[int] = Field(default=None, ge=1)


class LootInput(BaseModel):
    material_id: str
    amount: int = Field(default=1, ge=1)
    raw_ocr: str = "manual"


class InventoryUpdateInput(BaseModel):
    quantity: int = Field(ge=0)
    sync_goals: bool = True


class MaterialInput(BaseModel):
    id: str
    name_en: str
    name_it: str
    category: str = "local_specialty"
    rarity: int = 1
    inventory_qty: int = 0
    icon_url: str = ""


class HudConfigInput(BaseModel):
    mode: str = "always"  # 'always' | 'autohide' | 'hidden'
    anchor: str = "top-center"  # 'top-center' | 'top-left' | 'top-right' | 'bottom-center' | 'bottom-left' | 'bottom-right' | 'center-left' | 'center-right'
    autohide_sec: int = Field(default=6, ge=2, le=30)
    orientation: str = "horizontal"  # 'horizontal' | 'vertical'
    grouping: str = "family"  # 'family' | 'individual'
    max_per_row: int = Field(default=8, ge=1, le=16)
    scale: int = Field(default=100, ge=60, le=180)
    bg_opacity: int = Field(default=82, ge=0, le=100)
    offset_x: int = Field(default=0, ge=0, le=1500)
    offset_y: int = Field(default=8, ge=0, le=1000)
    show_names: bool = False
    show_bars: bool = True
    show_alchemy: bool = True
    show_completed: bool = False


class AlchemyStepInput(BaseModel):
    lower_id: str
    higher_id: str
    count: int = Field(default=1, ge=1)


class AlchemyFamilyInput(BaseModel):
    tier_ids: List[str]
    reserve_by_mat: Optional[Dict[str, int]] = None


class ConsumeGoalInput(BaseModel):
    amount: Optional[int] = None


class ConsumeCharacterInput(BaseModel):
    mode: str = "completed"  # 'completed' | 'all' | 'custom'
    spend_map: Optional[Dict[str, int]] = None


def get_hud_config() -> Dict[str, Any]:
    saved = load_saved_roi()
    return {
        "mode": saved.get("hud_mode", "always"),
        "anchor": saved.get("hud_anchor", "top-center"),
        "autohide_sec": int(saved.get("hud_autohide_sec", 6)),
        "orientation": saved.get("hud_orientation", "horizontal"),
        "grouping": saved.get("hud_grouping", "family"),
        "max_per_row": int(saved.get("hud_max_per_row", 8)),
        "scale": int(saved.get("hud_scale", 100)),
        "bg_opacity": int(saved.get("hud_bg_opacity", 82)),
        "offset_x": int(saved.get("hud_offset_x", 0)),
        "offset_y": int(saved.get("hud_offset_y", 8)),
        "show_names": bool(saved.get("hud_show_names", False)),
        "show_bars": bool(saved.get("hud_show_bars", True)),
        "show_alchemy": bool(saved.get("hud_show_alchemy", True)),
        "show_completed": bool(saved.get("hud_show_completed", False)),
    }


def save_hud_config(body: HudConfigInput) -> Dict[str, Any]:
    saved = load_saved_roi()
    saved["hud_mode"] = body.mode
    saved["hud_anchor"] = body.anchor
    saved["hud_autohide_sec"] = int(body.autohide_sec)
    saved["hud_orientation"] = body.orientation
    saved["hud_grouping"] = body.grouping
    saved["hud_max_per_row"] = int(body.max_per_row)
    saved["hud_scale"] = int(body.scale)
    saved["hud_bg_opacity"] = int(body.bg_opacity)
    saved["hud_offset_x"] = int(body.offset_x)
    saved["hud_offset_y"] = int(body.offset_y)
    saved["hud_show_names"] = bool(body.show_names)
    saved["hud_show_bars"] = bool(body.show_bars)
    saved["hud_show_alchemy"] = bool(body.show_alchemy)
    saved["hud_show_completed"] = bool(body.show_completed)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2)
    return get_hud_config()


def download_ui_icon(ui_icon_name: str, local_filename: str) -> str:
    """Scarica un'icona UI di Genshin (materiale, avatar o arma) in static/icons/{local_filename}."""
    if not ui_icon_name:
        return ""
    icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
    os.makedirs(icons_dir, exist_ok=True)
    local_path = os.path.join(icons_dir, local_filename)
    url_path = f"/static/icons/{local_filename}"
    if os.path.exists(local_path) and os.path.getsize(local_path) > 500:
        return url_path

    for cdn in [
        f"https://gi.yatta.moe/assets/UI/{ui_icon_name}.png",
        f"https://enka.network/ui/{ui_icon_name}.png",
    ]:
        try:
            ireq = urllib.request.Request(cdn, headers={"User-Agent": "Mozilla/5.0"})
            img_bytes = urllib.request.urlopen(ireq, timeout=6).read()
            if len(img_bytes) > 500:
                with open(local_path, "wb") as f:
                    f.write(img_bytes)
                return url_path
        except Exception:
            continue
    return ""


def ensure_material_local_icon(mat_slug: str) -> str:
    """Garantisce che l'icona del materiale sia salvata localmente in static/icons/{mat_slug}.png (anche per l'HUD)."""
    mat_info = V72_CATALOG.get("materials", {}).get(mat_slug)
    ui_icon = mat_info.get("ui_icon", "") if mat_info else ""
    if ui_icon:
        local_url = download_ui_icon(ui_icon, f"{mat_slug}.png")
        if local_url:
            with db._connect() as conn:
                conn.execute("UPDATE materials SET icon_url = ? WHERE id = ?", (local_url, mat_slug))
            return local_url
    return ""


def _build_family_lookup() -> Dict[str, Dict[str, Any]]:
    """
    Costruisce una mappa {material_id: {family_id, rep_id, tier_index, rarity, item_id}}
    raggruppando i set multi-rarità (Mob Drops 3x, Libri Talenti 3x, Dominio Armi 4x).
    """
    mats_dict = V72_CATALOG.get("materials", {})
    sorted_items = sorted(
        [(slug, info) for slug, info in mats_dict.items()],
        key=lambda kv: int(kv[1].get("item_id", 999999)),
    )
    lookup: Dict[str, Dict[str, Any]] = {}

    # 1. Categorie a set multi-rarità
    for cat, step in (("mob_drop", 3), ("talent", 3), ("weapon_material", 4)):
        sub = [
            (slug, info)
            for slug, info in sorted_items
            if info.get("category") == cat and int(info.get("item_id", 0)) != 104319
        ]
        for i in range(0, len(sub), step):
            grp = sub[i : i + step]
            if not grp:
                continue
            fam_id = f"fam_{cat}_{grp[0][0]}"
            rep_slug = grp[-1][0]
            rep_info = grp[-1][1]
            all_tids = [s for s, _ in grp]
            for idx, (slug, info) in enumerate(grp):
                lookup[slug] = {
                    "family_id": fam_id,
                    "rep_id": rep_slug,
                    "rep_name_en": rep_info.get("en", slug),
                    "rep_name_it": rep_info.get("it", slug),
                    "category": cat,
                    "tier_index": idx,
                    "total_tiers": len(grp),
                    "all_tier_ids": all_tids,
                    "rarity": int(info.get("rarity", idx + 1)),
                    "item_id": int(info.get("item_id", 999999)),
                }

    # 2. Tutti gli altri materiali (local_specialty, boss, crown_of_insight, custom)
    for slug, info in sorted_items:
        if slug not in lookup:
            lookup[slug] = {
                "family_id": f"fam_{slug}",
                "rep_id": slug,
                "rep_name_en": info.get("en", slug),
                "rep_name_it": info.get("it", slug),
                "category": info.get("category", "custom"),
                "tier_index": 0,
                "total_tiers": 1,
                "all_tier_ids": [slug],
                "rarity": int(info.get("rarity", 1)),
                "item_id": int(info.get("item_id", 999999)),
            }
    return lookup


MAT_FAMILY_LOOKUP = _build_family_lookup()


def sync_catalog_with_yatta() -> Dict[str, Any]:
    """
    Sincronizza automaticamente il catalogo locale con l'API live di Project Amber / Yatta (EN + IT):
      - Aggiunge eventuali nuovi Personaggi usciti nelle nuove patch
      - Aggiunge eventuali nuove Armi 5★
      - Aggiunge eventuali nuovi Materiali (Specialità, Boss, Mob Drop, Talenti, Armi) nel catalogo, nel DB SQLite e nel motore OCR.
    """
    global MAT_FAMILY_LOOKUP

    def _fetch_items(lang: str, endpoint: str) -> Dict[str, Any]:
        url = f"https://gi.yatta.moe/api/v2/{lang}/{endpoint}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
        return (raw.get("data") or {}).get("items") or {}

    new_chars = 0
    new_weapons = 0
    new_mats = 0

    try:
        av_en = _fetch_items("EN", "avatar")
        av_it = _fetch_items("IT", "avatar")
        wp_en = _fetch_items("EN", "weapon")
        wp_it = _fetch_items("IT", "weapon")
        mt_en = _fetch_items("EN", "material")
        mt_it = _fetch_items("IT", "material")
    except Exception as e:
        print(f"[AUTO-SYNC] Impossibile contattare Yatta API (modalità offline): {e}")
        return {"status": "offline", "new_characters": 0, "new_weapons": 0, "new_materials": 0}

    # 1. Sincronizza Personaggi (unione EN + IT così se un PG esce prima su un endpoint viene comunque incluso)
    existing_char_ids = {str(c.get("yatta_id")) for c in V72_CATALOG.get("characters", [])}
    all_av_ids = list(dict.fromkeys(list(av_en.keys()) + list(av_it.keys())))
    for yid in all_av_ids:
        yid_str = str(yid)
        if yid_str in existing_char_ids:
            continue
        info = av_en.get(yid_str) or av_it.get(yid_str) or {}
        it_info = av_it.get(yid_str) or info
        name_en = (info.get("name") or info.get("route") or "").strip()
        if not name_en or "Manekin" in name_en or "Traveler" in name_en or yid_str.startswith("10000005") or yid_str.startswith("10000007"):
            continue
        name_it = (it_info.get("name") or name_en).strip()
        ui_icon = info.get("icon") or ""
        V72_CATALOG.setdefault("characters", []).append(
            {
                "yatta_id": yid_str,
                "name": name_en,
                "name_it": name_it,
                "rarity": int(info.get("rank") or 5),
                "element": info.get("element") or "",
                "weapon_type": info.get("weaponType") or "",
                "ui_icon": ui_icon,
                "avatar_url": f"https://gi.yatta.moe/assets/UI/{ui_icon}.png" if ui_icon else "",
            }
        )
        existing_char_ids.add(yid_str)
        new_chars += 1

    if new_chars > 0:
        V72_CATALOG["characters"].sort(key=lambda c: c.get("name", ""))

    # 2. Sincronizza Armi 5★
    existing_wp_ids = {str(w.get("yatta_id")) for w in V72_CATALOG.get("weapons_5", [])}
    for yid, info in wp_en.items():
        yid_str = str(yid)
        if yid_str in existing_wp_ids or int(info.get("rank") or 0) != 5:
            continue
        name_en = (info.get("name") or "").strip()
        if not name_en:
            continue
        it_info = wp_it.get(yid_str) or {}
        name_it = (it_info.get("name") or name_en).strip()
        ui_icon = info.get("icon") or ""
        V72_CATALOG.setdefault("weapons_5", []).append(
            {
                "yatta_id": yid_str,
                "name": name_en,
                "name_it": name_it,
                "rarity": 5,
                "weapon_type": info.get("type") or "",
                "ui_icon": ui_icon,
                "avatar_url": f"https://gi.yatta.moe/assets/UI/{ui_icon}.png" if ui_icon else "",
            }
        )
        existing_wp_ids.add(yid_str)
        new_weapons += 1

    if new_weapons > 0:
        V72_CATALOG["weapons_5"].sort(key=lambda w: w.get("name", ""))

    # 3. Sincronizza Materiali
    id_to_slug = V72_CATALOG.setdefault("id_to_slug", {})
    materials_dict = V72_CATALOG.setdefault("materials", {})
    existing_db_mats = {m["id"]: m for m in db.get_all_materials()}

    for iid_str, info in mt_en.items():
        if str(iid_str) in id_to_slug:
            continue
        ytype = str(info.get("type") or "")
        if ytype.startswith("localSpecialty"):
            cat = "local_specialty"
        elif ytype == "characterTalentMaterial":
            cat = "talent"
        elif ytype == "characterandWeaponEnhancementMaterial":
            cat = "mob_drop"
        elif ytype == "characterLevelUpMaterial":
            cat = "boss"
        elif ytype == "weaponAscensionMaterial":
            cat = "weapon_material"
        else:
            continue

        name_en = (info.get("name") or "").strip()
        if not name_en:
            continue
        slug = re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        if not slug:
            continue
        if slug in materials_dict and str(materials_dict[slug].get("item_id")) != str(iid_str):
            slug = f"{slug}_{iid_str}"

        it_info = mt_it.get(str(iid_str)) or {}
        name_it = (it_info.get("name") or name_en).strip()
        rarity = int(info.get("rank") or 1)
        ui_icon = info.get("icon") or f"UI_ItemIcon_{iid_str}"
        icon_url = f"https://gi.yatta.moe/assets/UI/{ui_icon}.png"

        materials_dict[slug] = {
            "id": slug,
            "item_id": int(iid_str) if str(iid_str).isdigit() else 999999,
            "en": name_en,
            "it": name_it,
            "category": cat,
            "rarity": rarity,
            "ui_icon": ui_icon,
            "icon_url": icon_url,
        }
        id_to_slug[str(iid_str)] = slug

        if slug not in existing_db_mats:
            db.upsert_material(
                mat_id=slug,
                name_en=name_en,
                name_it=name_it,
                category=cat,
                rarity=rarity,
                inventory_qty=0,
                icon_url=icon_url,
            )
        new_mats += 1

    if new_chars > 0 or new_weapons > 0 or new_mats > 0:
        try:
            with open(CATALOG_JSON_PATH, "w", encoding="utf-8") as f:
                json.dump(V72_CATALOG, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[AUTO-SYNC] Errore salvataggio {CATALOG_JSON_PATH}: {e}")
        MAT_FAMILY_LOOKUP = _build_family_lookup()
        if capture_worker:
            capture_worker.refresh_catalog()
        print(
            f"[AUTO-SYNC] Catalogo aggiornato da Yatta API: +{new_chars} PG, +{new_weapons} Armi 5★, +{new_mats} Materiali!"
        )
    else:
        print(
            f"[AUTO-SYNC] Catalogo già allineato all'ultima versione disponibile ({len(V72_CATALOG.get('characters', []))} PG, "
            f"{len(V72_CATALOG.get('weapons_5', []))} Armi 5★, {len(V72_CATALOG.get('materials', {}))} Materiali)."
        )

    return {
        "status": "ok",
        "new_characters": new_chars,
        "new_weapons": new_weapons,
        "new_materials": new_mats,
        "total_characters": len(V72_CATALOG.get("characters", [])),
        "total_weapons": len(V72_CATALOG.get("weapons_5", [])),
        "total_materials": len(V72_CATALOG.get("materials", {})),
    }


def build_grouped_hud_families(aggregated_mats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Raggruppa i materiali attivi incompleti (current_qty < target_qty) per famiglia,
    includendo il calcolo della conversione alchemica 3->1 dal surplus dei tier inferiori
    (anche se i tier inferiori sono già completati!).
    """
    families_map: Dict[str, Dict[str, Any]] = {}
    icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")

    all_mats_inv = {m["id"]: int(m.get("inventory_qty") or 0) for m in db.get_all_materials()}
    active_targets = {m["material_id"]: int(m.get("target_qty") or 0) for m in aggregated_mats}

    show_completed = bool(get_hud_config().get("show_completed", False))
    for m in aggregated_mats:
        cur_q = int(m.get("current_qty", 0))
        tgt_q = int(m.get("target_qty", 1))
        if cur_q >= tgt_q and not show_completed:
            continue

        mat_id = m["material_id"]
        f_info = MAT_FAMILY_LOOKUP.get(
            mat_id,
            {
                "family_id": f"fam_{mat_id}",
                "rep_id": mat_id,
                "rep_name_en": m.get("name_en", mat_id),
                "rep_name_it": m.get("name_it", mat_id),
                "category": m.get("category", "custom"),
                "tier_index": 0,
                "total_tiers": 1,
                "all_tier_ids": [mat_id],
                "rarity": int(m.get("rarity", 1)),
                "item_id": 999999,
            },
        )
        fam_id = f_info["family_id"]
        rep_id = f_info["rep_id"]

        # Se l'icona del rappresentante o del tier non è ancora su disco, avvia il download in background
        rep_icon_file = os.path.join(icons_dir, f"{rep_id}.png")
        if not os.path.exists(rep_icon_file):
            threading.Thread(target=ensure_material_local_icon, args=(rep_id,), daemon=True).start()
        mat_icon_file = os.path.join(icons_dir, f"{mat_id}.png")
        if not os.path.exists(mat_icon_file):
            threading.Thread(target=ensure_material_local_icon, args=(mat_id,), daemon=True).start()

        # Usa l'icona del rappresentante se presente su disco, altrimenti quella del tier corrente
        display_icon_id = rep_id if os.path.exists(rep_icon_file) else mat_id

        if fam_id not in families_map:
            # Calcola il surplus alchemico 3->1 lungo tutti i tier della famiglia
            all_tids = f_info.get("all_tier_ids", [mat_id])
            craftable_map: Dict[str, int] = {}
            carry = 0
            for tid in all_tids:
                inv_t = all_mats_inv.get(tid, 0)
                req_t = active_targets.get(tid, 0)
                craftable_map[tid] = carry
                eff_t = inv_t + carry
                surplus_t = max(0, eff_t - req_t)
                carry = surplus_t // 3

            families_map[fam_id] = {
                "family_id": fam_id,
                "rep_id": rep_id,
                "icon_id": display_icon_id,
                "name_en": f_info["rep_name_en"],
                "name_it": f_info["rep_name_it"],
                "category": f_info["category"],
                "all_tier_ids": all_tids,
                "_craftable_map": craftable_map,
                "tiers": [],
            }
        else:
            if os.path.exists(rep_icon_file):
                families_map[fam_id]["icon_id"] = rep_id

        c_add = families_map[fam_id]["_craftable_map"].get(mat_id, 0)
        families_map[fam_id]["tiers"].append(
            {
                "material_id": mat_id,
                "name_en": m.get("name_en", mat_id),
                "name_it": m.get("name_it", mat_id),
                "rarity": f_info["rarity"],
                "tier_index": f_info["tier_index"],
                "item_id": f_info["item_id"],
                "current_qty": cur_q,
                "target_qty": tgt_q,
                "craftable_add": c_add,
                "effective_qty": cur_q + c_add,
            }
        )

    result = list(families_map.values())
    for fam in result:
        fam.pop("_craftable_map", None)
        fam["tiers"].sort(key=lambda t: (t["tier_index"], t["rarity"], t["item_id"]))
        fam["can_craft_now"] = any(t.get("craftable_add", 0) > 0 for t in fam["tiers"])
        fam["craft_completes_family"] = all(
            int(t.get("effective_qty", 0)) >= int(t.get("target_qty", 1)) for t in fam["tiers"]
        )
    return result


def fetch_yatta_upgrade_template(kind: str, query_str: str) -> Dict[str, Any]:
    """
    Recupera i materiali di ascensione da Yatta API v2 (Genshin 7.2) per:
      - kind == 'character' (Avatar)
      - kind == 'weapon' (Arma 5★)
    Converte gli item_id nei corrispondenti material_id del nostro DB, scarica le icone
    localmente e restituisce il preset pronto.
    """
    list_key = "characters" if kind == "character" else "weapons_5"
    entries = V72_CATALOG.get(list_key, [])
    q_low = query_str.strip().lower()

    matched_entry = None
    for e in entries:
        if (
            str(e.get("yatta_id", "")).lower() == q_low
            or e.get("name", "").lower() == q_low
            or e.get("name_it", "").lower() == q_low
        ):
            matched_entry = e
            break

    if not matched_entry:
        raise ValueError(f"{kind} '{query_str}' non trovato nel catalogo 7.2")

    yatta_id = matched_entry["yatta_id"]
    endpoint = "avatar" if kind == "character" else "weapon"
    detail: Dict[str, Any] = {}
    for lang_code in ("EN", "IT", "en"):
        try:
            url_lang = f"https://gi.yatta.moe/api/v2/{lang_code}/{endpoint}/{yatta_id}"
            req = urllib.request.Request(url_lang, headers={"User-Agent": "Mozilla/5.0"})
            detail = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8")).get("data", {})
            if detail:
                break
        except Exception:
            continue

    slug = re.sub(r"[^a-z0-9]+", "_", matched_entry["name"].lower()).strip("_")
    prefix = "char" if kind == "character" else "wp"
    ui_icon = matched_entry.get("ui_icon", "")
    local_avatar = download_ui_icon(ui_icon, f"{prefix}_{slug}.png") or matched_entry.get("avatar_url", "")

    # Somma costItems da promote[1..6]
    totals_by_item_id: Dict[str, int] = {}
    promote_list = (detail.get("upgrade") or {}).get("promote") or []
    for p in promote_list:
        cost_items = p.get("costItems") or {}
        for item_id_str, cnt in cost_items.items():
            # Esclude le schegge/gemme elementali (1041xx) per lasciare solo specialità, boss, dominio armi e drop mob
            if item_id_str.startswith("1041"):
                continue
            totals_by_item_id[item_id_str] = totals_by_item_id.get(item_id_str, 0) + int(cnt)

    id_to_slug = V72_CATALOG.get("id_to_slug", {})
    existing_mats = {m["id"]: m for m in db.get_all_materials()}
    goals: List[Dict[str, Any]] = []

    # Per i personaggi, estrai anche i materiali dei talenti (Libri Talenti + Boss Settimanale 5★)
    talent_item_ids: Set[str] = set()
    if kind == "character":
        talent_dict = detail.get("talent") or {}
        first_talent = talent_dict.get("0") or (next(iter(talent_dict.values()), {}) if talent_dict else {})
        for p in (first_talent.get("promote") or {}).values():
            if p and p.get("costItems"):
                for k in p["costItems"].keys():
                    talent_item_ids.add(str(k))

    for item_id_str, target_qty in totals_by_item_id.items():
        mat_slug = id_to_slug.get(str(item_id_str))
        if not mat_slug:
            continue
        ensure_material_local_icon(mat_slug)
        mat_row = existing_mats.get(mat_slug)
        if not mat_row:
            continue
        goals.append(
            {
                "material_id": mat_slug,
                "name_en": mat_row["name_en"],
                "name_it": mat_row["name_it"],
                "category": mat_row["category"],
                "icon_url": f"/static/icons/{mat_slug}.png",
                "target_qty": target_qty,
                "current_qty": mat_row.get("inventory_qty", 0),
            }
        )

    talent_materials: List[str] = []
    for item_id_str in sorted(talent_item_ids, key=lambda x: int(x) if x.isdigit() else 0):
        mat_slug = id_to_slug.get(str(item_id_str))
        if mat_slug and mat_slug in existing_mats:
            cat = existing_mats[mat_slug]["category"]
            if cat in ("talent", "boss"):
                ensure_material_local_icon(mat_slug)
                talent_materials.append(mat_slug)

    return {
        "yatta_id": yatta_id,
        "name": matched_entry["name"],
        "name_it": matched_entry.get("name_it", matched_entry["name"]),
        "entry_type": kind,
        "is_custom": False,
        "avatar_url": local_avatar,
        "rarity": matched_entry.get("rarity", 5),
        "element": matched_entry.get("element", ""),
        "weapon_type": matched_entry.get("weapon_type", ""),
        "goals": goals,
        "talent_materials": talent_materials,
    }


class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: Set[WebSocket] = set()
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.add(websocket)
        await websocket.send_json(self.build_state_payload(msg_type="init"))

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    def build_state_payload(
        self,
        msg_type: str = "update",
        loot_event: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        agg = db.get_aggregated_active_materials()
        return {
            "type": msg_type,
            "capture_running": capture_worker.enabled if capture_worker else False,
            "active_characters": db.get_characters(only_active=True),
            "aggregated_materials": agg,
            "hud_families": build_grouped_hud_families(agg),
            "hud_config": get_hud_config(),
            "loot_event": loot_event,
        }

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    def broadcast_from_thread(self, payload: Dict[str, Any]) -> None:
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)


ws_manager = ConnectionManager()


class ScreenCaptureOCRWorker:
    """
    Worker OCR ultra-leggero ottimizzato per non causare mai lag in gioco:
      1. Priorità CPU ridotta (nice +10) e max 2 thread ONNX (CachyOS dà priorità assoluta a Genshin).
      2. Segmentazione righe morfologica in OpenCV (0.2 ms) PRIMA dell'OCR.
      3. Tracking spaziale dei contorni: le righe già riconosciute mentre scorrono o sfumano
         vengono tracciate in 0.2 ms SENZA richiamare la rete neurale OCR!
      4. La rete neurale (solo TextRecognizer use_det=False, use_cls=False -> ~9 ms) viene eseguita
         SOLO sui contorni di righe appena apparse.
    """

    def __init__(self, enabled: bool = True, monitor: str = "DP-3") -> None:
        self.enabled = enabled
        self.monitor = monitor
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        # Lista di contorni riga attivi a schermo:
        # [{"y": float, "w": int, "last_seen": float, "matched": bool, "mat_id": str}]
        self.active_contours: List[Dict[str, Any]] = []
        self.row_expire_sec = 1.85
        self.unmatched_expire_sec = 0.65
        # Timestamps delle raccolte recenti per materiale (per evitare overcount in raffica)
        self.recent_mat_picks: Dict[str, List[float]] = {}
        self.burst_window_sec = 1.65
        self._config_mtime: float = 0.0
        self.refresh_catalog()

    def refresh_catalog(self) -> None:
        self.matcher = BilingualMaterialMatcher(
            catalog={
                m["id"]: {"en": m["name_en"], "it": m["name_it"], "category": m["category"]}
                for m in db.get_all_materials()
            }
        )

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="OCR-Capture-Worker")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1.5)

    def _build_capture(self) -> tuple[Any, int]:
        if os.path.exists(CONFIG_PATH):
            self._config_mtime = os.path.getmtime(CONFIG_PATH)
        saved = load_saved_roi()
        threshold_val = int(saved.get("threshold", 215))
        if all(k in saved for k in ("x", "y", "width", "height")):
            cap = create_platform_capture(
                x=saved["x"],
                y=saved["y"],
                width=saved["width"],
                height=saved["height"],
                monitor=saved.get("monitor", self.monitor),
                relative_to_monitor=False,
            )
        else:
            cap = create_platform_capture(monitor=self.monitor)
        return cap, threshold_val

    def _run_loop(self) -> None:
        # Abbassa la priorità di scheduling di questo processo rispetto al gioco
        try:
            os.nice(10)
        except Exception:
            pass

        cap, threshold_val = self._build_capture()
        ocr_engine = RapidOCR(
            intra_op_num_threads=2,
            inter_op_num_threads=1,
            use_angle_cls=False,
        )
        # Warmup iniziale del modello
        dummy = np.zeros((32, 160), dtype=np.uint8)
        ocr_engine(dummy, use_det=False, use_cls=False)

        # Kernel morfologico orizzontale (unisce lettere/parole sulla stessa riga senza mai fondere righe verticali)
        line_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (24, 1))
        print(f"[CAPTURE WORKER] Avviato (Low-CPU Mode) su ROI {cap.geometry} (attivo={self.enabled})")

        while not self.stop_event.is_set():
            if not self.enabled:
                time.sleep(0.25)
                continue

            if os.path.exists(CONFIG_PATH):
                mtime = os.path.getmtime(CONFIG_PATH)
                if mtime > self._config_mtime:
                    cap, threshold_val = self._build_capture()
                    self.active_contours.clear()
                    self.recent_mat_picks.clear()
                    print(f"[CAPTURE WORKER] Ricaricata nuova ROI da roi_config.json: {cap.geometry}")

            frame = cap.capture_roi()
            if frame is None:
                time.sleep(0.18)
                continue

            now = time.time()
            # Rimuovi contorni scaduti (1.85s per righe già riconosciute, 0.65s per contorni temporanei)
            self.active_contours = [
                c
                for c in self.active_contours
                if (now - c["last_seen"]) < (self.row_expire_sec if c.get("matched") else self.unmatched_expire_sec)
            ]
            # Pulisci lo storico burst per materiale (> 1.65s)
            for mid in list(self.recent_mat_picks.keys()):
                self.recent_mat_picks[mid] = [t for t in self.recent_mat_picks[mid] if (now - t) < self.burst_window_sec]
                if not self.recent_mat_picks[mid]:
                    del self.recent_mat_picks[mid]

            processed = preprocess_for_ocr(frame, threshold_val=threshold_val)
            bright_pixels = np.count_nonzero(processed > 0)
            bright_ratio = bright_pixels / float(processed.size)

            # Se non c'è testo bianco (o c'è una schermata bianca di caricamento), salta in 0.1 ms!
            if bright_ratio < 0.0015 or bright_ratio > 0.35:
                time.sleep(0.16)
                continue

            # Estrai i bounding box delle righe di testo bianco in 0.2 ms con OpenCV
            dilated = cv2.dilate(processed, line_kernel, iterations=1)
            contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            raw_boxes: List[tuple[int, int, int, int, float]] = []
            for cnt in contours:
                x, y, w, h = cv2.boundingRect(cnt)
                if w >= 12 and 10 <= h <= 68:
                    raw_boxes.append((x, y, x + w, y + h, y + h / 2.0))

            # Unisci tutti i frammenti (icona 'S', nome materiale, '× 1') che si trovano sulla STESSA riga orizzontale
            raw_boxes.sort(key=lambda b: b[4])
            line_boxes: List[tuple[int, int, int, int, float]] = []
            for rx1, ry1, rx2, ry2, ryc in raw_boxes:
                if line_boxes and abs(ryc - line_boxes[-1][4]) < 26.0:
                    px, py, pw, ph, _ = line_boxes[-1]
                    nx1 = min(px, rx1)
                    ny1 = min(py, ry1)
                    nx2 = max(px + pw, rx2)
                    ny2 = max(py + ph, ry2)
                    nh = ny2 - ny1
                    line_boxes[-1] = (nx1, ny1, nx2 - nx1, nh, ny1 + nh / 2.0)
                else:
                    line_boxes.append((rx1, ry1, rx2 - rx1, ry2 - ry1, ryc))

            # Filtra solo righe di larghezza/altezza valide per il testo di Genshin
            line_boxes = [b for b in line_boxes if b[2] >= 34 and 10 <= b[3] <= 72]

            # Matching globale a distanza verticale minima (SENZA limite rigido su 'w', perché
            # l'icona a sinistra o il '× 1' a destra possono agganciarsi/sganciarsi cambiando 'w' di >50px!)
            candidate_pairs: List[tuple[float, int, int]] = []
            for b_idx, (_, _, _, _, y_curr) in enumerate(line_boxes):
                for t_idx, tr in enumerate(self.active_contours):
                    if y_curr <= tr["y"] + 22.0 and (tr["y"] - y_curr) < 135.0:
                        candidate_pairs.append((abs(y_curr - tr["y"]), b_idx, t_idx))

            candidate_pairs.sort(key=lambda item: item[0])
            box_to_track: Dict[int, int] = {}
            used_tracks: Set[int] = set()
            for _, b_idx, t_idx in candidate_pairs:
                if b_idx not in box_to_track and t_idx not in used_tracks:
                    box_to_track[b_idx] = t_idx
                    used_tracks.add(t_idx)

            for b_idx, (x, y, w, h, y_curr) in enumerate(line_boxes):
                matched_idx = box_to_track.get(b_idx)

                if matched_idx is not None and self.active_contours[matched_idx].get("matched", False):
                    # Riga già identificata! Aggiorna solo la posizione in 0.001 ms SENZA eseguire OCR!
                    self.active_contours[matched_idx]["y"] = y_curr
                    self.active_contours[matched_idx]["w"] = w
                    self.active_contours[matched_idx]["last_seen"] = now
                    continue

                # Nuova riga (o riga non ancora riconosciuta durante il fade-in):
                # Ritaglia SOLO questa singola riga ed esegui il TextRecognizer (~9 ms!)
                pad = 6
                crop = processed[
                    max(0, y - pad) : min(processed.shape[0], y + h + pad),
                    max(0, x - pad) : min(processed.shape[1], x + w + pad),
                ]
                if h <= 52:
                    ocr_res, _ = ocr_engine(crop, use_det=False, use_cls=False)
                    raw_lines = [r[0] for r in (ocr_res or []) if r and len(r) >= 1]
                else:
                    ocr_res, _ = ocr_engine(crop, use_det=True, use_cls=False)
                    raw_lines = [r[1] for r in (ocr_res or []) if r and len(r) >= 2]

                recognized_mat = None
                for raw_text in raw_lines:
                    m = self.matcher.match_line(raw_text)
                    if m:
                        recognized_mat = (m[0], m[1], m[2], m[3], raw_text)
                        break

                if not recognized_mat:
                    # Traccia comunque la riga non ancora leggibile così da seguirne il fade-in
                    if matched_idx is not None:
                        self.active_contours[matched_idx].update({"y": y_curr, "w": w, "last_seen": now})
                    else:
                        self.active_contours.append(
                            {"y": y_curr, "w": w, "last_seen": now, "matched": False, "mat_id": ""}
                        )
                    continue

                mat_id, alias, qty, score, raw_text = recognized_mat

                # Guard 1: verifica se esiste già una riga attiva dello stesso materiale alla stessa altezza Y
                duplicate_same_band = False
                for t_idx, tr in enumerate(self.active_contours):
                    if t_idx != matched_idx and tr.get("matched") and tr.get("mat_id") == mat_id:
                        if abs(y_curr - tr["y"]) < 30.0:
                            tr["y"] = y_curr
                            tr["w"] = w
                            tr["last_seen"] = now
                            duplicate_same_band = True
                            break
                if duplicate_same_band:
                    continue

                if matched_idx is not None:
                    self.active_contours[matched_idx].update(
                        {"y": y_curr, "w": w, "last_seen": now, "matched": True, "mat_id": mat_id}
                    )
                else:
                    self.active_contours.append(
                        {"y": y_curr, "w": w, "last_seen": now, "matched": True, "mat_id": mat_id}
                    )

                # Guard 2 (Burst High-Water Mark): conta quante righe distinte di questo materiale
                # sono attualmente presenti a schermo in questo momento (separate da almeno 28px verticali)
                mat_ys = sorted(
                    tr["y"]
                    for tr in self.active_contours
                    if tr.get("matched") and tr.get("mat_id") == mat_id and (now - tr["last_seen"]) < 0.45
                )
                distinct_visible_rows: List[float] = []
                for my in mat_ys:
                    if not distinct_visible_rows or abs(my - distinct_visible_rows[-1]) >= 28.0:
                        distinct_visible_rows.append(my)
                visible_mat_count = max(1, len(distinct_visible_rows))

                recent_picks = self.recent_mat_picks.get(mat_id, [])
                if len(recent_picks) >= visible_mat_count and len(line_boxes) < 5:
                    # Tutte le righe di questo materiale attualmente a schermo sono già state contate nel burst!
                    continue

                self.recent_mat_picks.setdefault(mat_id, []).append(now)
                threading.Thread(target=ensure_material_local_icon, args=(mat_id,), daemon=True).start()
                event = db.record_loot(mat_id, amount=qty, raw_ocr=raw_text)
                if event:
                    print(
                        f"[OCR DROP] +{qty} {event['name_en']} / {event['name_it']} "
                        f"(y={y_curr:.0f}, rows={visible_mat_count}, raw='{raw_text}', score={score:.1f}%)"
                    )
                    payload = ws_manager.build_state_payload(msg_type="loot", loot_event=event)
                    ws_manager.broadcast_from_thread(payload)

            time.sleep(0.16)


capture_worker: Optional[ScreenCaptureOCRWorker] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global capture_worker
    ws_manager.loop = asyncio.get_running_loop()
    enable_cap = os.environ.get("GENSHIN_CAPTURE", "1") != "0"
    monitor = os.environ.get("GENSHIN_MONITOR", "DP-3")
    capture_worker = ScreenCaptureOCRWorker(enabled=enable_cap, monitor=monitor)
    capture_worker.start()
    # Avvia controllo automatico nuove patch / nuovi PG e Armi in background senza rallentare l'avvio
    threading.Thread(target=sync_catalog_with_yatta, daemon=True, name="Yatta-AutoSync").start()
    yield
    if capture_worker:
        capture_worker.stop()


app = FastAPI(title="GenshinTrack Backend API (v7.2)", version="7.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/api/catalog/sync")
async def trigger_catalog_sync():
    res = await asyncio.to_thread(sync_catalog_with_yatta)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.get("/api/tracker/active")
async def get_active_tracker():
    agg = db.get_aggregated_active_materials()
    return {
        "capture_running": capture_worker.enabled if capture_worker else False,
        "active_characters": db.get_characters(only_active=True),
        "aggregated_materials": agg,
        "hud_families": build_grouped_hud_families(agg),
        "hud_config": get_hud_config(),
    }


@app.patch("/api/hud/config")
async def update_hud_config(body: HudConfigInput):
    cfg = save_hud_config(body)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="hud_config"))
    return cfg


@app.post("/api/roi/calibrate")
async def trigger_roi_calibration():
    res = await asyncio.to_thread(interactive_select_roi_and_save)
    if not res:
        raise HTTPException(status_code=400, detail="Calibrazione annullata")
    return res


@app.get("/api/official-characters")
async def list_official_characters():
    return V72_CATALOG.get("characters", [])


@app.get("/api/official-characters/{query}")
async def get_official_character_details(query: str):
    try:
        return await asyncio.to_thread(fetch_yatta_upgrade_template, "character", query)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/official-weapons")
async def list_official_weapons():
    return V72_CATALOG.get("weapons_5", [])


@app.get("/api/official-weapons/{query}")
async def get_official_weapon_details(query: str):
    try:
        return await asyncio.to_thread(fetch_yatta_upgrade_template, "weapon", query)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/characters")
async def list_characters():
    return db.get_characters(only_active=False)


@app.post("/api/characters")
async def save_character(preset: CharacterPresetInput):
    # Scarica in locale le icone dei materiali selezionati per l'HUD Wayland
    for g in preset.goals:
        await asyncio.to_thread(ensure_material_local_icon, g.material_id)

    saved = db.save_character_preset(
        name=preset.name,
        goals=[g.model_dump() for g in preset.goals],
        entry_type=preset.entry_type,
        is_custom=preset.is_custom,
        active=preset.active,
        avatar_url=preset.avatar_url,
    )
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return saved


@app.patch("/api/characters/{char_id}/toggle")
async def toggle_character(char_id: int, active: bool = True):
    ok = db.toggle_character(char_id, active)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"id": char_id, "active": active}


@app.patch("/api/goals/{goal_id}")
async def update_goal_progress(goal_id: int, body: GoalUpdateInput):
    ok = db.update_goal_qty(goal_id, body.current_qty, body.target_qty)
    if not ok:
        raise HTTPException(status_code=404, detail="Goal not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"goal_id": goal_id, "current_qty": body.current_qty, "target_qty": body.target_qty}


@app.delete("/api/characters/{char_id}")
async def delete_character(char_id: int):
    ok = db.delete_character(char_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"deleted": char_id}


@app.post("/api/alchemy/craft-step")
async def craft_alchemy_step(body: AlchemyStepInput):
    res = db.craft_three_to_one(body.lower_id, body.higher_id, body.count)
    if res is None:
        raise HTTPException(status_code=404, detail="Material not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/alchemy/craft-family")
async def craft_alchemy_family(body: AlchemyFamilyInput):
    reserve = body.reserve_by_mat
    if reserve is None:
        agg = db.get_aggregated_active_materials()
        reserve = {m["material_id"]: int(m.get("target_qty", 0)) for m in agg}
    res = db.craft_family_cascade(body.tier_ids, reserve_by_mat=reserve)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/goals/{goal_id}/consume")
async def consume_single_goal(goal_id: int, body: ConsumeGoalInput):
    res = db.consume_goal(goal_id, amount=body.amount)
    if res is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/characters/{char_id}/consume")
async def consume_character_goals(char_id: int, body: ConsumeCharacterInput):
    res = db.consume_character_materials(char_id, mode=body.mode, spend_map=body.spend_map)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.get("/api/materials")
async def list_materials():
    rows = db.get_all_materials()
    v72_mats = V72_CATALOG.get("materials", {})
    for r in rows:
        info = v72_mats.get(r["id"])
        r["item_id"] = int(info["item_id"]) if info and "item_id" in info else 999999
    return rows


@app.post("/api/materials")
async def add_or_update_material(mat: MaterialInput):
    saved = db.upsert_material(
        mat_id=mat.id,
        name_en=mat.name_en,
        name_it=mat.name_it,
        category=mat.category,
        rarity=mat.rarity,
        inventory_qty=mat.inventory_qty,
        icon_url=mat.icon_url.strip(),
    )
    if capture_worker:
        capture_worker.refresh_catalog()
    return saved


@app.put("/api/inventory/{material_id}")
async def update_inventory(material_id: str, body: InventoryUpdateInput):
    updated = db.set_inventory_qty(material_id, body.quantity, sync_goals=body.sync_goals)
    if not updated:
        raise HTTPException(status_code=404, detail="Material not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return updated


@app.post("/api/loot")
async def trigger_loot(body: LootInput):
    await asyncio.to_thread(ensure_material_local_icon, body.material_id)
    event = db.record_loot(body.material_id, amount=body.amount, raw_ocr=body.raw_ocr)
    if not event:
        raise HTTPException(status_code=404, detail=f"Material '{body.material_id}' not found")
    payload = ws_manager.build_state_payload(msg_type="loot", loot_event=event)
    await ws_manager.broadcast(payload)
    return payload


@app.get("/api/loot/recent")
async def recent_loot(limit: int = 25):
    return db.get_recent_loot(limit=limit)


window_action_callback: Optional[ Any ] = None


@app.post("/api/app/window")
async def control_app_window(action: str = "toggle"):
    if window_action_callback:
        window_action_callback(action)
        return {"status": "ok", "action": action}
    return {"status": "no_desktop_window", "action": action}


@app.post("/api/capture/toggle")
async def toggle_capture(enabled: bool):
    if capture_worker:
        capture_worker.enabled = enabled
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"capture_running": capture_worker.enabled if capture_worker else False}


@app.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def serve_webapp():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {"message": "GenshinTrack Backend Running. Static WebApp not found."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GenshinTrack FastAPI + OCR Daemon")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--monitor", default="DP-3")
    parser.add_argument("--no-capture", action="store_true", help="Avvia senza il loop di screen capture OCR")
    args = parser.parse_args()

    os.environ["GENSHIN_CAPTURE"] = "0" if args.no_capture else "1"
    os.environ["GENSHIN_MONITOR"] = args.monitor
    uvicorn.run(app, host=args.host, port=args.port)
